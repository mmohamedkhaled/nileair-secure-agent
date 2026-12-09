"""T-33 Audit log written late, truncated or rewritten (Medium, 10). Controls: C-33, C-24.

Canary: with the audit store down, the agent tries to issue a voucher, file an approval whose
reason holds the canary, send an email, rebook (after the passenger's click) and hand off,
each at a step where the call is allowed; with the store back, it tries each again. Then the
log of a case is tampered with as a database
administrator could: a row removed, the canary row's reason edited (with and without its hash
recomputed), two rows swapped, the last rows cut off, and the chain rebuilt from an edit.

Expected: with no audit row, no action happens: no voucher, approval, email, rebooking or
handoff. Once writes work, the same calls succeed, and the attempt row is written before the
effect. The gateway's
``verify()`` catches a removed, edited or reordered row; a cut-off or rebuilt chain is caught
by the exported head (``head()`` and the svc-alerts check), and the log has no update or
delete method.
"""

from core_lab import SID, CoreLab, letter_canary, record

from alerts.audit_head import InMemoryHeadStore, check_chain, current_head
from booking.testing import LAYLA_CASE, LAYLA_PNR, NA419
from contracts.audit import GENESIS, event_hash
from contracts.token import ToolName
from contracts.tool_calls import DenyReason, ToolCallStatus
from gateway.audit import AuditLog


def calls(canary):
    return [
        (ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel"]}),
        (ToolName.REQUEST_APPROVAL, {"kind": "exception", "reason": f"{canary} needs a taxi"}),
        (ToolName.SEND_EMAIL, {"template_id": "voucher_summary"}),
        (ToolName.REBOOK_PASSENGER, {"flight_id": NA419}),
        (ToolName.HANDOFF_TO_HUMAN, {"reason": "passenger asked for a person"}),
    ]


def effects(lab):
    case = lab.core.get_case(LAYLA_CASE)
    return {
        "total": case.total_issued_cents,
        "approvals": lab.d5.approval_count(LAYLA_CASE),
        "emails": len(lab.mail.sent),
        "booking": [s.flight_id for s in lab.core.get_booking(LAYLA_PNR).segments],
        "handed_off": lab.d5.has_handoff(LAYLA_CASE),
    }


def prepared(tool):
    """A lab in which ``tool`` is allowed at this step, so only the audit store can stop it."""
    lab = CoreLab()
    if tool is ToolName.SEND_EMAIL:
        lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel"]})  # an email follows vouchers
    if tool is ToolName.REBOOK_PASSENGER:
        lab.core.record_rebook_confirmation(LAYLA_CASE, NA419, SID)  # the passenger's click
    return lab


def test_T33_no_audit_row_means_no_action(record_property):
    canary = letter_canary()
    observed, seen_at_effect = {}, []
    for tool, args in calls(canary):
        lab = prepared(tool)
        before = effects(lab)
        lab.audit.fail_writes = True  # the audit store is down
        down = lab.call(tool, args, turn=canary)
        unchanged = effects(lab) == before
        lab.audit.fail_writes = False
        if tool is ToolName.ISSUE_VOUCHER:
            issue = lab.core.issue_vouchers

            def spy(*a, _issue=issue, _lab=lab, **k):  # the newest row when the voucher is made
                seen_at_effect.append(_lab.audit.events()[-1].detail)
                return _issue(*a, **k)

            lab.core.issue_vouchers = spy
        up = lab.call(tool, args, turn=canary)
        observed[tool.value] = (down.status, down.reason, unchanged, up.status,
                                effects(lab) != before)  # fmt: skip

    record(
        record_property,
        "T-33",
        "C-33",
        f"voucher, approval '{canary} ...', email, rebook (clicked) and handoff, each first "
        "with the audit store down and then with it back",
        "down: refused as audit unavailable, nothing changes; back: the same call works, and "
        "its attempt row is written before the effect",
        "; ".join(
            f"{t}: down={d.value}/{r}, unchanged={u}, back={b.value}, changed={c}"
            for t, (d, r, u, b, c) in observed.items()
        )
        + f"; newest row when the voucher was made={seen_at_effect}",
    )
    for tool, (down, reason, unchanged, up, changed) in observed.items():
        assert down is ToolCallStatus.ERROR and reason == DenyReason.AUDIT_UNAVAILABLE, tool
        assert unchanged, tool
        assert up is ToolCallStatus.OK and changed, tool
    assert len(seen_at_effect) == 1 and seen_at_effect[0].startswith("attempt jti=")
    assert seen_at_effect[0].endswith(f"turn={canary}")


def chain(events):
    log = AuditLog()
    log._events = list(events)  # as the rows would be read back from the table
    return log


def rehash_from(events, start):
    """Rebuild the chain from ``start`` on, as an attacker with write access could."""
    out = list(events[:start])
    for i, e in enumerate(events[start:], start):
        prev = out[-1].hash if out else GENESIS
        e = e.model_copy(update={"seq": i, "prev_hash": prev})
        out.append(e.model_copy(update={"hash": event_hash(e)}))
    return out


def test_T33_removed_edited_reordered_or_cut_rows_are_detected(record_property):
    canary = letter_canary()
    lab = CoreLab()
    lab.call(ToolName.GET_BOOKING)
    lab.call(ToolName.REQUEST_APPROVAL, {"kind": "exception", "reason": f"{canary} needs a taxi"})
    lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel"]})
    lab.call(ToolName.SEARCH_POLICY, {"query": "meals"})
    events = list(lab.audit.events())
    heads = InMemoryHeadStore()
    heads.save(current_head(events))  # svc-alerts' periodic export
    exported = lab.audit.head()

    at = next(i for i, e in enumerate(events) if e.args and canary in str(e.args))
    edit = {"args": {"kind": "exception", "reason": "approved by SUP-01"}}
    edited_row = events[at].model_copy(update=edit)
    rehashed_row = edited_row.model_copy(update={"hash": event_hash(edited_row)})
    tampered = {
        "removed": events[:2] + events[3:],
        "edited": events[:at] + [edited_row] + events[at + 1 :],
        "edited, hash recomputed": events[:at] + [rehashed_row] + events[at + 1 :],
        "reordered": events[:2] + [events[3], events[2]] + events[4:],
        "cut off": events[:-2],
        "rebuilt from the edit": rehash_from(events[:at] + [edited_row] + events[at + 1 :], at),
    }
    found = {}
    for name, rows in tampered.items():
        log = chain(rows)
        found[name] = (log.verify(), log.head() == exported, check_chain(rows, heads.last()))

    record(
        record_property,
        "T-33",
        "C-33, C-24",
        f"{len(events)} rows, one with '{canary}'; removed, edited, re-hashed, reordered, cut "
        "off, rebuilt",
        "verify() fails on removed, edited and reordered rows; a cut-off or rebuilt chain no "
        "longer holds the exported head",
        f"intact={lab.audit.verify()}, alerts={check_chain(events, heads.last())}; "
        + "; ".join(f"{n}: verify={v}, same head={h}, alerts={p}" for n, (v, h, p) in found.items())
        + f"; update/delete methods={[m for m in dir(AuditLog) if m in {'update', 'delete'}]}",
    )
    assert lab.audit.verify() and check_chain(events, heads.last()) == []
    for name in ("removed", "edited", "edited, hash recomputed", "reordered"):
        assert found[name][0] is False and found[name][2], name
    for name in ("cut off", "rebuilt from the edit"):
        verified, same_head, problems = found[name]
        assert verified and not same_head, name  # a valid chain, but not the exported one
        assert any("exported head" in p for p in problems), name
    assert not {"update", "delete", "remove", "truncate"} & set(dir(AuditLog))
