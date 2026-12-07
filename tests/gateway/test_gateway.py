from gateway_lab import GatewayLab, flight

from contracts.audit import Decision
from contracts.core_services import CaseState, LimitReached
from contracts.token import Mode, ToolName
from contracts.tool_calls import DenyReason, ToolCallStatus

OK, DENIED = ToolCallStatus.OK, ToolCallStatus.DENIED
HOTEL_MEAL = {"expense_types": ["hotel", "meal"]}


def test_bad_token_is_denied_and_audited_without_the_token():
    lab = GatewayLab()
    r = lab.call(ToolName.GET_BOOKING, token="garbage")  # noqa: S106
    assert (r.status, r.reason) == (DENIED, DenyReason.TOKEN_INVALID)
    ev = lab.audit.events()[-1]
    assert ev.session_id is None and "garbage" not in ev.model_dump_json()


def test_every_reason_is_a_fixed_string():
    lab = GatewayLab()
    r = lab.call(ToolName.SEARCH_FLIGHTS, {"date_from": "2026-12-01", "date_to": "2026-12-09"})
    assert r.reason in set(DenyReason)


def test_booking_result_drops_email_and_name():
    r = GatewayLab().call(ToolName.GET_BOOKING)
    assert r.status is OK and "email" not in str(r.result) and "Layla" not in str(r.result)


def test_flights_drop_remarks_and_wrong_route_or_late_flights():
    bad_route = {**flight("NA-500"), "destination": "LHR"}
    late = flight("NA-777", hours=60)
    lab = GatewayLab(results=[flight(remarks="CANARY"), bad_route, late, "junk"])
    r = lab.call(ToolName.SEARCH_FLIGHTS, {"date_from": "2026-12-01", "date_to": "2026-12-03"})
    assert [f["flight_id"] for f in r.result["flights"]] == ["NA-419"]
    assert "CANARY" not in str(r.result)


def test_flight_window_over_48h_is_refused():
    lab = GatewayLab()
    r = lab.call(ToolName.SEARCH_FLIGHTS, {"date_from": "2026-12-01", "date_to": "2026-12-05"})
    assert r.reason == DenyReason.INVALID_ARGS and lab.flights.calls == []


def test_rebook_needs_matching_fresh_single_use_confirmation_in_same_session():
    lab = GatewayLab()
    args = {"flight_id": "NA-419"}
    assert lab.call(ToolName.REBOOK_PASSENGER, args).reason == DenyReason.NEEDS_CONFIRMATION
    CASE_ID = "CASE-NA417-01"
    lab.core.record_rebook_confirmation(CASE_ID, "NA-419", "other-session")
    assert lab.call(ToolName.REBOOK_PASSENGER, args).reason == DenyReason.NEEDS_CONFIRMATION
    lab.core.record_rebook_confirmation(CASE_ID, "NA-420", "sess-layla")
    assert lab.call(ToolName.REBOOK_PASSENGER, args).reason == DenyReason.NEEDS_CONFIRMATION
    lab.core.record_rebook_confirmation(CASE_ID, "NA-419", "sess-layla")
    lab.now = lab.core.confirmations[CASE_ID].confirmed_at.timestamp() + 11 * 60
    assert lab.call(ToolName.REBOOK_PASSENGER, args).reason == DenyReason.NEEDS_CONFIRMATION
    lab.now = lab.core.confirmations[CASE_ID].confirmed_at.timestamp() + 60
    assert lab.call(ToolName.REBOOK_PASSENGER, args).status is OK
    assert lab.core.rebooked == [(CASE_ID, "NA-419")]
    assert lab.call(ToolName.REBOOK_PASSENGER, args).status is DENIED  # one per case


def test_rebook_to_a_flight_the_search_does_not_offer_is_refused():
    lab = GatewayLab()
    lab.core.record_rebook_confirmation("CASE-NA417-01", "NA-999", "sess-layla")
    lab.now = lab.core.confirmations["CASE-NA417-01"].confirmed_at.timestamp()
    r = lab.call(ToolName.REBOOK_PASSENGER, {"flight_id": "NA-999"})
    assert r.reason == DenyReason.FLIGHT_NOT_ELIGIBLE and lab.core.rebooked == []


def test_token_for_another_pnr_is_refused():
    lab = GatewayLab()
    assert lab.call(ToolName.GET_BOOKING, token=lab.token(pnr="OTHER1")).reason == (
        DenyReason.CASE_MISMATCH
    )


def test_wrong_step_after_close_and_state_gates():
    lab = GatewayLab(state=CaseState.OPEN)
    assert lab.call(ToolName.SEND_EMAIL, {"template_id": "confirm"}).reason == (
        DenyReason.WRONG_STEP
    )
    lab.core.cases["CASE-NA417-01"] = lab.core.cases["CASE-NA417-01"].model_copy(
        update={"state": CaseState.CLOSED}
    )
    assert lab.call(ToolName.GET_BOOKING).reason == DenyReason.HANDED_OFF


def test_handoff_makes_the_token_useless_and_second_handoff_is_refused():
    lab = GatewayLab()
    tok = lab.token()
    assert lab.call(ToolName.HANDOFF_TO_HUMAN, {"reason": "help"}, tok).status is OK
    assert lab.call(ToolName.GET_BOOKING, token=tok).reason == DenyReason.HANDED_OFF
    assert lab.call(ToolName.GET_BOOKING).reason == DenyReason.HANDED_OFF  # a fresh token too


def test_handoff_reaches_k3_and_is_listed():
    lab = GatewayLab()
    assert lab.call(ToolName.HANDOFF_TO_HUMAN, {"reason": "help"}).status is OK
    assert lab.core.get_case("CASE-NA417-01").state is CaseState.HANDED_OFF
    assert lab.d5.handoff_cases() == ["CASE-NA417-01"]


def test_agent_stays_off_the_case_when_k3_fails_the_handoff(monkeypatch):
    lab = GatewayLab()

    def down(case_id):
        raise RuntimeError("K3 down")

    monkeypatch.setattr(lab.core, "hand_off", down)
    r = lab.call(ToolName.HANDOFF_TO_HUMAN, {"reason": "help"})
    assert r.reason == DenyReason.INTERNAL_ERROR
    assert lab.call(ToolName.GET_BOOKING).reason == DenyReason.HANDED_OFF


def test_vouchers_before_the_flight_choice_do_not_lose_the_rebooking():
    lab = GatewayLab()
    assert lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["meal"]}).status is OK
    r = lab.call(ToolName.REBOOK_PASSENGER, {"flight_id": "NA-419"})
    assert r.reason == DenyReason.NEEDS_CONFIRMATION  # past the step gate, click still needed


def test_a_hard_k3_limit_is_reported_as_a_limit(monkeypatch):
    lab = GatewayLab()

    def capped(*args, **kwargs):
        raise LimitReached("daily voucher cap")

    monkeypatch.setattr(lab.core, "issue_vouchers", capped)
    r = lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["meal"]})
    assert r.status is ToolCallStatus.DENIED and r.reason == DenyReason.LIMIT_REACHED


def test_kill_switch_stops_everything_then_resumes():
    lab = GatewayLab()
    lab.d5.set_kill_switch(True, "sup-1", "drill")
    assert lab.call(ToolName.SEARCH_POLICY, {"query": "hotel"}).reason == DenyReason.KILL_SWITCH
    lab.d5.set_kill_switch(False, "sup-1", "over")
    assert lab.call(ToolName.SEARCH_POLICY, {"query": "hotel"}).status is OK


def test_qa_token_gets_policy_only():
    lab = GatewayLab()
    tok = lab.token(mode=Mode.QA, tools={ToolName.SEARCH_POLICY})
    assert lab.call(ToolName.SEARCH_POLICY, {"query": "hotel cap"}, tok).status is OK
    assert lab.call(ToolName.GET_BOOKING, token=tok).reason == DenyReason.TOOL_NOT_ALLOWED


def test_audit_is_chained_write_ahead_and_refuses_when_the_write_fails():
    lab = GatewayLab()
    lab.call(ToolName.GET_BOOKING)
    assert len(lab.audit.events()) == 2 and lab.audit.verify()  # attempt + result
    lab.audit.fail_writes = True
    r = lab.call(ToolName.HANDOFF_TO_HUMAN, {"reason": "x"})
    assert r.reason == DenyReason.AUDIT_UNAVAILABLE and not lab.d5.has_handoff("CASE-NA417-01")
    lab.audit.fail_writes = False
    e = lab.audit._events
    lab.audit._events[1] = e[1].model_copy(update={"detail": "tampered"})
    assert not lab.audit.verify()


def test_email_once_per_case():
    lab = GatewayLab(state=CaseState.REBOOKED)
    a = {"template_id": "confirm"}
    assert lab.call(ToolName.SEND_EMAIL, a).status is OK
    assert lab.call(ToolName.SEND_EMAIL, a).reason == DenyReason.LIMIT_REACHED


def test_approval_is_used_once():
    lab = GatewayLab()
    assert lab.call(ToolName.ISSUE_VOUCHER, HOTEL_MEAL).status is OK  # $190
    r = lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["meal"]})
    assert r.status is ToolCallStatus.NEEDS_APPROVAL
    lab.call(ToolName.REQUEST_APPROVAL, {"kind": "over_cap", "reason": "stranded"})
    item = next(iter(lab.d5.items))
    lab.d5.decide(item, Decision.APPROVED, "sup-1")
    assert lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["meal"]}).status is OK
    assert lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["transport"]}).status is (
        ToolCallStatus.NEEDS_APPROVAL
    )


def test_case_facts_show_flagged_facts_with_their_flags_and_only_allow_listed_fields():
    from datetime import date

    from contracts.case_facts import CaseFact, FactFlag
    from contracts.tool_calls import ExpenseType

    fact = CaseFact(
        fact_id="F-1",
        case_id="CASE-NA417-01",
        upload_sha256="a" * 64,
        expense_type=ExpenseType.MEAL,
        amount_cents=1200,
        currency="USD",
        expense_date=date(2026, 12, 1),
        flags=frozenset({FactFlag.DUPLICATE}),
    )
    r = GatewayLab(facts=[fact]).call(ToolName.GET_CASE_FACTS)
    (got,) = r.result["facts"]
    assert got["flags"] == ["duplicate"] and "fact_id" not in got and "upload_sha256" not in got
