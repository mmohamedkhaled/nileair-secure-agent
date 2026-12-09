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


def test_a_job_whose_upload_vanishes_fails_closed_and_the_loop_survives(boxes):
    """RG-35 (a): intake deletes a timed-out job's .bin while the worker is reading it."""
    inbox, outbox = boxes
    submit(inbox, "job_0003abcd")
    (inbox / "job_0003abcd.bin").unlink()
    assert worker.run_job(inbox, outbox, "job_0003abcd", ECHO) == "job_0003abcd.failed"
    assert (outbox / "job_0003abcd.failed").read_bytes() == b"bad_request"


# Starts a helper that would outlive the parser, prints its PID and exits at once.
LINGER = ("-c", "import json,subprocess,sys;"
          "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);"
          "print(json.dumps({'helper':p.pid}))")  # fmt: skip


@pytest.mark.skipif(sys.platform == "win32", reason="process groups are POSIX")
def test_a_helper_the_parser_started_dies_with_the_job(boxes):
    """RG-35 (b): the child's whole process group is killed after the job."""
    import os
    import time

    inbox, outbox = boxes
    submit(inbox, "job_0004abcd")
    assert worker.run_job(inbox, outbox, "job_0004abcd", LINGER) == "job_0004abcd.json"
    helper = json.loads((outbox / "job_0004abcd.json").read_text())["helper"]
    for _ in range(50):
        try:
            os.kill(helper, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail(f"helper {helper} outlived its job")


def test_each_child_gets_a_private_temporary_folder_that_is_removed(boxes):
    inbox, outbox = boxes
    show_tmp = ("-c", "import json,os;print(json.dumps({'tmp':os.environ['TMPDIR']}))")
    submit(inbox, "job_0005abcd")
    worker.run_job(inbox, outbox, "job_0005abcd", show_tmp)
    tmp = Path(json.loads((outbox / "job_0005abcd.json").read_text())["tmp"])
    assert tmp.name.startswith("job-") and not tmp.exists()
