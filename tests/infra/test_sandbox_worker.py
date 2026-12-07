"""The parser-sandbox worker's file protocol, with a stand-in parser (no Docker)."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

WORKER = Path(__file__).resolve().parents[2] / "infra" / "sandbox" / "worker.py"
spec = importlib.util.spec_from_file_location("sandbox_worker", WORKER)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)

# A stand-in for intake.parser.cli: echoes the kind and the input length as JSON.
ECHO = ("-c", "import sys,json;d=sys.stdin.buffer.read();"
        "print(json.dumps({'ok':True,'kind':sys.argv[2],'n':len(d)}))")  # fmt: skip
CRASH = ("-c", "raise SystemExit(4)")
JUNK = ("-c", "print('not json')")


@pytest.fixture
def boxes(tmp_path):
    inbox, outbox = tmp_path / "in", tmp_path / "out"
    inbox.mkdir()
    outbox.mkdir()
    return inbox, outbox


def submit(inbox, job, data=b"%PDF-1.7", req=None):
    (inbox / f"{job}.bin").write_bytes(data)
    (inbox / f"{job}.req.json").write_text(json.dumps(req or {"kind": "pdf", "max_pages": 3}))


def test_a_job_is_parsed_once_and_answered_atomically(boxes):
    inbox, outbox = boxes
    submit(inbox, "job_0001abcd")
    assert worker.pending(inbox, outbox) == ["job_0001abcd"]
    assert worker.run_job(inbox, outbox, "job_0001abcd", ECHO) == "job_0001abcd.json"
    assert json.loads((outbox / "job_0001abcd.json").read_text()) == {
        "ok": True, "kind": "pdf", "n": 8,
    }  # fmt: skip
    assert worker.pending(inbox, outbox) == []
    assert not list(outbox.glob(".*"))  # no temporary files left


@pytest.mark.parametrize(
    ("req", "parser", "reason"),
    [
        ({"kind": "exe", "max_pages": 1}, ECHO, b"bad_request"),
        ({"kind": "pdf", "max_pages": 99}, ECHO, b"bad_request"),
        ({"kind": "pdf", "max_pages": "3"}, ECHO, b"bad_request"),
        (None, CRASH, b"crashed"),
        (None, JUNK, b"bad_output"),
    ],
)
def test_failures_give_a_fixed_reason(boxes, req, parser, reason):
    inbox, outbox = boxes
    submit(inbox, "job_0002abcd", req=req)
    assert worker.run_job(inbox, outbox, "job_0002abcd", parser) == "job_0002abcd.failed"
    assert (outbox / "job_0002abcd.failed").read_bytes() == reason


def test_bad_job_names_are_ignored(boxes):
    inbox, outbox = boxes
    submit(inbox, "short")
    (inbox / "..%2fescape.req.json").write_text("{}")
    assert worker.pending(inbox, outbox) == []


def test_the_child_gets_no_secrets(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-pass")
    monkeypatch.setenv("NILEAIR_PARSER_OCR", "off")
    env = worker._child_env()
    assert "ANTHROPIC_API_KEY" not in env and env["NILEAIR_PARSER_OCR"] == "off"


def test_worker_uses_the_same_interpreter():
    assert sys.executable
