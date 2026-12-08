"""Intake's event log for the alert service (R-05b, RG-23): one JSON object per line."""

import json
import logging
from datetime import UTC, datetime

from alerts.signals import Kind, from_intake_line
from intake.events import EventLog

AT = datetime(2026, 11, 6, 22, 0, tzinfo=UTC)


def test_a_hidden_text_event_is_one_json_line_alerts_can_read(tmp_path):
    path = tmp_path / "intake.jsonl"
    log = EventLog(path, clock=lambda: AT)
    log.hidden_text("a" * 64, case_id="CASE-NA417-01")
    log.hidden_text("b" * 64, case_id="CASE-NA419-02")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0]) == {
        "event": "intake.hidden_text_flag",
        "case_id": "CASE-NA417-01",
        "sha256": "a" * 64,
        "at": "2026-11-06T22:00:00+00:00",
    }
    signal = from_intake_line(lines[0])  # Rinal's reader in svc-alerts
    assert signal.kind is Kind.HIDDEN_TEXT_FLAG and signal.case_id == "CASE-NA417-01"
    assert signal.at == AT


def test_a_partner_event_has_no_case_id(tmp_path):
    path = tmp_path / "intake.jsonl"
    EventLog(path, clock=lambda: AT).hidden_text("c" * 64, partner_id="P-HTL-01")
    line = path.read_text(encoding="utf-8").strip()
    assert json.loads(line) == {
        "event": "intake.hidden_text_flag",
        "sha256": "c" * 64,
        "at": "2026-11-06T22:00:00+00:00",
        "partner_id": "P-HTL-01",
    }
    signal = from_intake_line(line)
    assert signal.kind is Kind.HIDDEN_TEXT_FLAG and signal.case_id is None


def test_a_write_failure_is_logged_not_raised(tmp_path, caplog):
    caplog.set_level(logging.ERROR, logger="intake")
    EventLog(tmp_path, clock=lambda: AT).hidden_text("d" * 64, case_id="CASE-1")  # a folder
    assert "intake.event_write_failed" in caplog.text
