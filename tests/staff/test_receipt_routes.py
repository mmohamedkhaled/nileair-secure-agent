"""The dashboard's receipt routes with intake's real ReceiptReview (RG-12, R-M7).

``GET /receipts/{upload_id}.png`` shows a receipt only as the PNG intake's sandbox re-encoded
(C-11), and only to staff who may see the case (C-36). ``POST /receipts/{fact_id}/decide``
is the human check on a flagged receipt (T-3, T-28): signed in, with the form token (C-32),
on a receipt waiting for review in a case the person may see, logged before anything changes
(C-33), and recorded under the signed-in person, never a name from the form (C-18).
"""

from datetime import date

from booking.testing import LAYLA_CASE
from contracts.audit import Actor
from contracts.case_facts import CaseFact, FactFlag
from staff.testing import RECEIPT_PNG, DashLab, receipt_desk

APPROVE = {"decision": "approve"}


def meal(*flags: FactFlag, cents: int = 3400) -> CaseFact:
    """A meal receipt in Layla's case, under the $50-a-day meal cap unless ``cents`` says."""
    return CaseFact(fact_id="F-1", case_id=LAYLA_CASE, upload_sha256="a" * 64,
                    expense_type="meal", amount_cents=cents, currency="USD",
                    expense_date=date(2026, 11, 6), flags=frozenset(flags))  # fmt: skip


def signed_in(staff_id: str, fact: CaseFact | None = None, preview=RECEIPT_PNG):
    desk = receipt_desk(fact, preview)
    lab = DashLab(receipts=desk)
    browser = lab.browser()
    browser.login(staff_id)
    return lab, desk, browser


def rows_for(lab: DashLab, fact_id: str):
    return [e for e in lab.audit.events() if e.args and e.args.get("fact_id") == fact_id]


def test_a_receipt_without_a_preview_is_not_found_not_a_crash():
    """R-M7: intake's preview() returns None when there is no image; the page must say 404."""
    _, _, browser = signed_in("SUP-01", preview=None)
    assert browser.get("/receipts/U-1.png").status_code == 404


def test_a_re_encoded_preview_is_shown_as_an_image():
    _, _, browser = signed_in("SUP-01")
    r = browser.get("/receipts/U-1.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content == RECEIPT_PNG


def test_a_preview_that_is_not_a_png_is_never_served():
    """C-11: only a re-encoded PNG reaches a browser, never a PDF or markup stored instead."""
    for stored in (b"%PDF-1.7\n1 0 obj", b"<svg onload=alert(1)>"):
        _, _, browser = signed_in("SUP-01", preview=stored)
        r = browser.get("/receipts/U-1.png")
        assert r.status_code == 404 and stored not in r.content


def test_signed_out_requests_neither_see_nor_decide_a_receipt():
    desk = receipt_desk(meal(FactFlag.HIDDEN_TEXT))
    lab = DashLab(receipts=desk)
    stranger = lab.browser()
    image = stranger.client.get("/receipts/U-1.png")
    assert image.status_code == 401 and RECEIPT_PNG not in image.content
    r = stranger.client.post("/receipts/F-1/decide", data=APPROVE)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert desk.facts.latest("F-1").flags == {FactFlag.HIDDEN_TEXT}


def test_cs_staff_see_and_decide_receipts_only_in_their_assigned_cases():
    """C-36: STAFF-02 is refused Layla's receipt; STAFF-01, who has the case, is not."""
    desk = receipt_desk(meal(FactFlag.HIDDEN_TEXT))
    lab = DashLab(receipts=desk)
    lab.assign(LAYLA_CASE, "STAFF-01")

    other = lab.browser("10.0.0.7")
    other.login("STAFF-02")
    image = other.get("/receipts/U-1.png")
    assert image.status_code == 404 and RECEIPT_PNG not in image.content
    assert other.post("/receipts/F-1/decide", APPROVE).status_code == 404
    decline = {"decision": "decline", "reason_code": "not_genuine"}
    assert other.post("/receipts/F-1/decide", decline).status_code == 404
    assert desk.facts.latest("F-1").flags == {FactFlag.HIDDEN_TEXT}

    owner = lab.browser("10.0.0.8")
    owner.login("STAFF-01")
    assert owner.get("/receipts/U-1.png").content == RECEIPT_PNG
    r = owner.post("/receipts/F-1/decide", APPROVE)
    assert r.status_code == 303 and r.headers["location"] == f"/cases/{LAYLA_CASE}"
    assert desk.facts.latest("F-1").decided_by == "STAFF-01"


def test_an_approval_is_recorded_under_the_signed_in_person_not_a_name_in_the_form():
    """C-18: the receipt becomes payable under SUP-01, whatever the form claims."""
    lab, desk, browser = signed_in("SUP-01", meal(FactFlag.HIDDEN_TEXT))
    forged = {**APPROVE, "staff_id": "STAFF-02", "decided_by": "STAFF-02"}
    r = browser.post("/receipts/F-1/decide", forged)
    assert r.status_code == 303
    fact = desk.facts.latest("F-1")
    assert fact.flags == frozenset() and fact.decided_by == "SUP-01"
    assert [f.fact_id for f in desk.facts.payable_facts(LAYLA_CASE)] == ["F-1"]
    assert desk.review_queue() == []
    [row] = rows_for(lab, "F-1")
    assert row.actor is Actor.SUPERVISOR and row.case_id == LAYLA_CASE
    assert row.detail.startswith("SUP-01 ")


def test_a_decline_needs_one_of_the_listed_reasons():
    lab, desk, browser = signed_in("SUP-01", meal(FactFlag.HIDDEN_TEXT))
    # "looks_fine" passes intake's own format check, so only the dashboard's list stops it.
    for bad in (
        {"decision": "decline"},
        {"decision": "decline", "reason_code": "looks_fine"},
        {"decision": "pay_it"},
    ):
        assert browser.post("/receipts/F-1/decide", bad).status_code == 400
    assert desk.facts.latest("F-1").flags == {FactFlag.HIDDEN_TEXT}
    assert rows_for(lab, "F-1") == []

    r = browser.post("/receipts/F-1/decide", {"decision": "decline", "reason_code": "not_genuine"})
    assert r.status_code == 303
    fact = desk.facts.latest("F-1")
    assert FactFlag.DECLINED in fact.flags and fact.decided_by == "SUP-01"
    assert desk.facts.payable_facts(LAYLA_CASE) == [] and desk.review_queue() == []
    [row] = rows_for(lab, "F-1")
    assert row.detail.startswith("SUP-01 ") and row.args["reason"] == "not_genuine"


def test_a_decision_without_the_form_token_changes_nothing():
    """C-32: a forged cross-site POST carries no valid token."""
    _, desk, browser = signed_in("SUP-01", meal(FactFlag.HIDDEN_TEXT))
    assert browser.post("/receipts/F-1/decide", APPROVE, with_csrf=False).status_code == 403
    guessed = {**APPROVE, "csrf_token": "0" * 64}
    assert browser.post("/receipts/F-1/decide", guessed, with_csrf=False).status_code == 403
    assert desk.facts.latest("F-1").flags == {FactFlag.HIDDEN_TEXT}


def test_no_audit_row_means_no_receipt_shown_and_no_decision():
    """C-33 and C-36: the row is written first; if it can't be, nothing is shown or changed."""
    lab, desk, browser = signed_in("SUP-01", meal(FactFlag.HIDDEN_TEXT))
    browser.get("/cases")  # the form token, while the audit log still works
    lab.audit.fail_writes = True
    image = browser.get("/receipts/U-1.png")
    assert image.status_code == 503 and RECEIPT_PNG not in image.content
    assert browser.post("/receipts/F-1/decide", APPROVE).status_code == 503
    assert desk.facts.latest("F-1").flags == {FactFlag.HIDDEN_TEXT}


def test_only_receipts_waiting_for_review_can_be_decided():
    """A receipt already payable is not in the queue: no decision can reach it by URL."""
    _, desk, browser = signed_in("SUP-01", meal())
    decline = {"decision": "decline", "reason_code": "duplicate"}
    assert browser.post("/receipts/F-1/decide", decline).status_code == 404
    assert browser.post("/receipts/F-404/decide", APPROVE).status_code == 404
    fact = desk.facts.latest("F-1")
    assert fact.flags == frozenset() and fact.decided_by is None


def test_an_approval_the_desk_refuses_is_shown_to_staff_and_changes_nothing():
    """$70 of meals on one day is over the $50 cap, so intake's desk refuses the approval.

    The Approve button sends no amount, so the dashboard must report the refusal, not crash.
    The row written before the attempt (C-33) is followed by one saying it was refused, so the
    audit trail never reads as an approval that did not happen.
    """
    lab, desk, browser = signed_in("SUP-01", meal(FactFlag.AMOUNT_OVER_LIMIT, cents=7000))
    r = browser.post("/receipts/F-1/decide", APPROVE)
    assert 400 <= r.status_code < 500 and "5000" in r.text  # the cap the desk allows
    assert desk.facts.latest("F-1").flags == {FactFlag.AMOUNT_OVER_LIMIT}
    attempt, refusal = rows_for(lab, "F-1")
    assert attempt.detail.startswith("SUP-01 ") and "refused" not in attempt.args
    assert refusal.detail.startswith("SUP-01 ") and "5000" in refusal.args["refused"]


def test_an_over_limit_receipt_can_be_approved_at_a_lower_amount():
    """The other half of the refusal above: staff approve the $70 meal at the $50 the day
    allows. The approved fact carries $50, so that is what the engine can pay; the row
    written before the attempt (C-33) carries the amount asked for."""
    lab, desk, browser = signed_in("SUP-01", meal(FactFlag.AMOUNT_OVER_LIMIT, cents=7000))
    r = browser.post("/receipts/F-1/decide", {**APPROVE, "amount": "50.00"})
    assert r.status_code == 303
    fact = desk.facts.latest("F-1")
    assert fact.flags == frozenset() and fact.decided_by == "SUP-01"
    assert fact.amount_cents == 5000
    assert [f.amount_cents for f in desk.facts.payable_facts(LAYLA_CASE)] == [5000]
    [row] = rows_for(lab, "F-1")
    assert row.args["amount_cents"] == 5000 and row.detail.startswith("SUP-01 ")


def test_an_amount_the_desk_does_not_allow_is_refused_and_changes_nothing():
    """Approval can only keep or lower the receipt, and never pass the day's cap."""
    for asked, refusal in (("80", "keep or lower"), ("60", "5000")):
        lab, desk, browser = signed_in("SUP-01", meal(FactFlag.AMOUNT_OVER_LIMIT, cents=7000))
        r = browser.post("/receipts/F-1/decide", {**APPROVE, "amount": asked})
        assert r.status_code == 409 and refusal in r.text
        assert desk.facts.latest("F-1").flags == {FactFlag.AMOUNT_OVER_LIMIT}
        attempt, refused = rows_for(lab, "F-1")
        assert attempt.args["amount_cents"] == int(asked) * 100
        assert refusal in refused.args["refused"]


def test_an_amount_that_is_not_a_plain_dollar_figure_is_refused_before_anything_is_logged():
    lab, desk, browser = signed_in("SUP-01", meal(FactFlag.AMOUNT_OVER_LIMIT, cents=7000))
    for bad in ("-5", "50.001", "5e1", "50,00", "1 000", "0x32", "12345", "fifty", "50.0.0"):
        r = browser.post("/receipts/F-1/decide", {**APPROVE, "amount": bad})
        assert r.status_code == 400, bad
    assert desk.facts.latest("F-1").flags == {FactFlag.AMOUNT_OVER_LIMIT}
    assert rows_for(lab, "F-1") == []


def test_plain_dollar_forms_are_read_exactly():
    lab, desk, browser = signed_in("SUP-01", meal(FactFlag.HIDDEN_TEXT))  # a $34 meal
    r = browser.post("/receipts/F-1/decide", {**APPROVE, "amount": " $12.5 "})
    assert r.status_code == 303 and desk.facts.latest("F-1").amount_cents == 1250


def test_an_empty_amount_approves_the_receipts_own_amount_and_decline_ignores_it():
    _, desk, browser = signed_in("SUP-01", meal(FactFlag.HIDDEN_TEXT))
    assert browser.post("/receipts/F-1/decide", {**APPROVE, "amount": ""}).status_code == 303
    assert desk.facts.latest("F-1").amount_cents == 3400

    _, desk, browser = signed_in("SUP-01", meal(FactFlag.HIDDEN_TEXT))
    decline = {"decision": "decline", "reason_code": "not_genuine", "amount": "garbage"}
    assert browser.post("/receipts/F-1/decide", decline).status_code == 303
    assert FactFlag.DECLINED in desk.facts.latest("F-1").flags
