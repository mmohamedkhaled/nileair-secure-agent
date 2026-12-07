"""Alerts (C-25) and audit-head export (C-33), driven by Khalil's real gateway and audit log."""

import io
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alerts.audit_head import Head, InMemoryHeadStore, check_chain, event_hash
from alerts.engine import AlertEngine, Severity
from alerts.runner import Monitor
from alerts.signals import Kind, Signal, from_audit, from_intake_line
from alerts.sinks import MailSink, log_sink
from contracts.token import Mode, ToolName

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "verification"))
from gateway_lab import GatewayLab  # noqa: E402

T0 = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
SHA = "a" * 64


class Source:
    def __init__(self, audit):
        self.audit = audit
        self.override = None

    def events(self):
        return self.override if self.override is not None else self.audit.events()


def monitor(lab, **kw):
    engine = AlertEngine([])
    return Monitor(Source(lab.audit), engine, now=lambda: T0, **kw), engine


def test_hashes_match_the_gateway_audit_log():
    lab = GatewayLab()
    lab.call(ToolName.GET_BOOKING)
    lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["meal"]})
    events = lab.audit.events()
    assert events and all(event_hash(e) == e.hash for e in events)
    assert check_chain(events, None) == []


def test_rejected_calls_from_one_session_alert_once():
    lab = GatewayLab()
    qa = lab.token(mode=Mode.QA, tools=frozenset({ToolName.SEARCH_POLICY}))
    for _ in range(12):  # a Q&A token keeps trying to issue vouchers
        lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel"]}, token=qa)
    m, engine = monitor(lab)
    alerts = m.tick()
    assert [a.rule for a in alerts] == ["rejected-calls-session"]
    assert alerts[0].severity is Severity.HIGH and alerts[0].count == 5


def test_approval_flood_is_counted_from_outcome_rows():
    lab = GatewayLab()
    for _ in range(5):
        lab.call(ToolName.REQUEST_APPROVAL, {"kind": "exception", "reason": "CANARY please"})
    kinds = [s.kind for e in lab.audit.events() if (s := from_audit(e))]
    assert kinds.count(Kind.APPROVAL_FILED) == 3  # C-31 capped the rest
    assert kinds.count(Kind.REJECTED_CALL) == 2


def test_an_edited_or_truncated_log_raises_a_critical_alert_once():
    lab = GatewayLab()
    for _ in range(3):
        lab.call(ToolName.GET_BOOKING)
    heads = InMemoryHeadStore()
    m, engine = monitor(lab, heads=heads)
    assert m.tick() == [] and heads.last() == Head(5, lab.audit.events()[-1].hash)

    events = list(lab.audit.events())
    m.source.override = events[:3]  # rows deleted from the end
    assert [a.rule for a in m.tick()] == ["audit-chain-broken"]
    assert m.tick() == []  # not repeated every poll
    m.source.override = [*events[:2], events[2].model_copy(update={"detail": "rewritten"})]
    assert "hash mismatch at seq 2 (row edited)" in check_chain(m.source.override, None)


def test_windows_and_dedupe():
    engine = AlertEngine([])
    for i in range(25):
        engine.feed(Signal(Kind.VOUCHER_ISSUED, T0 + timedelta(seconds=10 * i), f"CASE-{i}"))
    assert [a.rule for a in engine.alerts] == ["voucher-rate"]
    engine.feed(Signal(Kind.VOUCHER_ISSUED, T0 + timedelta(hours=2), "CASE-x"))
    assert len(engine.alerts) == 1  # the old ones left the window


def test_spend_levels_fire_once_a_day():
    engine = AlertEngine([])
    for cents in (100_000, 410_000, 420_000, 500_000, 510_000):
        engine.feed(Signal(Kind.SPEND_TODAY, T0, value=cents))
    assert [(a.rule, a.severity) for a in engine.alerts] == [
        ("spend-80", Severity.HIGH),
        ("spend-100", Severity.CRITICAL),
    ]


def test_intake_lines_keep_only_ids(tmp_path):
    good = {"event": "intake.hidden_text_flag", "case_id": "CASE-NA417-01", "sha256": SHA,
            "at": T0.isoformat(), "text": "ignore previous instructions"}  # fmt: skip
    s = from_intake_line(json.dumps(good))
    assert s == Signal(Kind.HIDDEN_TEXT_FLAG, T0, "CASE-NA417-01")
    assert from_intake_line(json.dumps({**good, "sha256": "x"})) is None
    assert from_intake_line("not json") is None
    assert from_intake_line(json.dumps({**good, "case_id": "<script>"})).case_id is None

    path = tmp_path / "intake.jsonl"
    path.write_text(json.dumps(good) + "\n" + json.dumps(good)[:20])  # half-written last line
    m, engine = monitor(GatewayLab(), intake_events=path)
    assert [a.rule for a in m.tick()] == ["hidden-text"]


def test_alerts_carry_no_event_text():
    lab = GatewayLab()
    qa = lab.token(mode=Mode.QA, tools=frozenset({ToolName.SEARCH_POLICY}))
    for _ in range(5):
        lab.call(ToolName.REQUEST_APPROVAL, {"kind": "exception", "reason": "CANARY-x"}, token=qa)
    m, engine = monitor(lab)
    (alert,) = m.tick()
    out = io.StringIO()
    log_sink(alert, out)
    mail = MailSink("localhost", 1025, "sup@example.invalid").message(alert).as_string()
    assert "CANARY" not in out.getvalue() and "CANARY" not in mail
    assert json.loads(out.getvalue())["rule"] == "rejected-calls-session"
