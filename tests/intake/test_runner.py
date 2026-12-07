"""OCR engines, the parser CLI and the runners. The child process never sees our secrets."""

import json
import os
import threading
import time
from pathlib import Path

import pytest
from seed.documents import CLEAN_RECEIPT_LINES, clean_receipt_pdf

from contracts.runtime import SANDBOX_JOB_ID
from intake.models import Reason, UploadKind
from intake.parser.ocr import FakeOcr, tesseract_available
from intake.parser.result import ParseResult
from intake.runner import InProcessRunner, SandboxRunner, SubprocessRunner, child_env
from intake.testing import load_worker, serve_sandbox_jobs


def test_fake_ocr_returns_texts_in_order_then_repeats_the_last():
    ocr = FakeOcr(["one", "two"])
    assert [ocr.read(None), ocr.read(None), ocr.read(None)] == ["one", "two", "two"]


def test_in_process_runner_uses_fake_ocr():
    runner = InProcessRunner(FakeOcr(["\n".join(CLEAN_RECEIPT_LINES)]))
    r = runner.parse(clean_receipt_pdf(), UploadKind.PDF, 3)
    assert r.ok and r.pages[0].ocr_text.startswith("Lotus Terminal Cafe")


def test_child_env_drops_secrets(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("NILEAIR_TOKEN_PRIVATE_KEY_FILE", "./secrets/token_signing.key")
    env = child_env("off")
    assert "ANTHROPIC_API_KEY" not in env and "NILEAIR_TOKEN_PRIVATE_KEY_FILE" not in env
    assert env["NILEAIR_PARSER_OCR"] == "off" and "services" in env["PYTHONPATH"]
    assert set(env) <= {"PYTHONPATH", "NILEAIR_PARSER_OCR", "SYSTEMROOT", "PATH"}


def test_subprocess_runner_round_trip_without_ocr():
    r = SubprocessRunner(ocr_mode="off").parse(clean_receipt_pdf(), UploadKind.PDF, 3)
    assert r.ok and "Total EGP 1 700.00" in r.pages[0].visible_text
    assert r.preview_png.startswith(b"\x89PNG")  # bytes survive the JSON hop


def test_subprocess_runner_garbage_is_unparseable():
    r = SubprocessRunner(ocr_mode="off").parse(b"%PDF-1.4 junk", UploadKind.PDF, 3)
    assert not r.ok and r.error is Reason.UNPARSEABLE


def test_subprocess_runner_refuses_tesseract_mode_without_tesseract(monkeypatch):
    if tesseract_available():
        pytest.skip("Tesseract is installed here")
    r = SubprocessRunner(ocr_mode="tesseract").parse(clean_receipt_pdf(), UploadKind.PDF, 3)
    assert not r.ok and r.error is Reason.UNPARSEABLE  # the CLI exits 3: no silent OCR-off


@pytest.mark.skipif(not tesseract_available(), reason="Tesseract not installed")
def test_real_tesseract_reads_the_clean_receipt():
    from intake.parser.ocr import TesseractOcr

    r = InProcessRunner(TesseractOcr()).parse(clean_receipt_pdf(), UploadKind.PDF, 3)
    text = r.pages[0].ocr_text
    assert "1 700.00" in text or "1,700.00" in text or "1700.00" in text


def test_posix_children_get_memory_and_cpu_limits():  # I-4 (review)
    from intake.runner import CHILD_MEMORY_BYTES, resource_limiter

    class FakeResource:
        RLIMIT_AS, RLIMIT_CPU = "AS", "CPU"
        calls = []

        def setrlimit(self, which, limits):
            self.calls.append((which, limits))

    fake = FakeResource()
    resource_limiter(fake, timeout_s=30.0)()
    assert ("AS", (CHILD_MEMORY_BYTES, CHILD_MEMORY_BYTES)) in fake.calls
    assert ("CPU", (31, 31)) in fake.calls


def test_the_limiter_is_passed_to_the_child_only_on_posix(monkeypatch):
    import subprocess

    import intake.runner as runner

    seen = {}

    def fake_run(command, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(command, 1, b"", b"")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    monkeypatch.setattr(runner, "_POSIX", True)
    monkeypatch.setattr(runner, "_resource_module", lambda: object())
    SubprocessRunner(ocr_mode="off").parse(b"%PDF-", UploadKind.PDF, 3)
    assert callable(seen.get("preexec_fn"))
    seen.clear()
    monkeypatch.setattr(runner, "_POSIX", False)
    SubprocessRunner(ocr_mode="off").parse(b"%PDF-", UploadKind.PDF, 3)
    assert seen.get("preexec_fn") is None


# --- SandboxRunner: Rinal's no-network container over the K8 inbox and outbox (R-05a) -----

WORKER_PATH = Path(__file__).resolve().parents[2] / "infra" / "sandbox" / "worker.py"


def answer_requests(inbox, outbox, reply, *, seen=None, count=1):
    """Play the sandbox: for each request, ``reply(job, upload, request)`` gives the outbox
    file's name suffix (``json`` or ``failed``) and bytes. Answers ``count`` requests."""

    def run():
        deadline = time.monotonic() + 10
        done = set()
        while time.monotonic() < deadline and len(done) < count:
            for req in inbox.glob("*.req.json"):
                job = req.name.removesuffix(".req.json")
                if job in done:
                    continue
                done.add(job)
                upload = (inbox / f"{job}.bin").read_bytes()  # written before the request
                if seen is not None:
                    seen.append(job)
                answer = reply(job, upload, json.loads(req.read_text()))
                if answer is not None:  # renamed into place whole, as the real worker does
                    suffix, data = answer
                    tmp = outbox / f".{job}.{suffix}.tmp"
                    tmp.write_bytes(data)
                    os.replace(tmp, outbox / f"{job}.{suffix}")
            time.sleep(0.01)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


@pytest.fixture
def boxes(tmp_path):
    inbox, outbox = tmp_path / "inbox", tmp_path / "outbox"
    inbox.mkdir()
    outbox.mkdir()
    return inbox, outbox


def parsed_clean_receipt():
    return InProcessRunner(None).parse(clean_receipt_pdf(), UploadKind.PDF, 3)


def test_sandbox_runner_writes_the_k8_request_and_reads_the_answer(boxes):
    inbox, outbox = boxes
    pdf, expected = clean_receipt_pdf(), parsed_clean_receipt()
    got = {}

    def reply(job, upload, request):
        got.update(upload=upload, request=request)
        return "json", expected.model_dump_json().encode()

    thread = answer_requests(inbox, outbox, reply)
    r = SandboxRunner(inbox, outbox, timeout_s=5, poll_s=0.01).parse(pdf, UploadKind.PDF, 3)
    thread.join(5)
    assert got == {"upload": pdf, "request": {"kind": "pdf", "max_pages": 3}}
    assert r.ok and r.pages[0].visible_text == expected.pages[0].visible_text
    assert r.preview_png == expected.preview_png  # bytes survive the file exchange
    assert list(inbox.iterdir()) == [] and list(outbox.iterdir()) == []  # intake cleans up


def test_a_failed_answer_is_unparseable(boxes):
    inbox, outbox = boxes
    answer_requests(inbox, outbox, lambda job, upload, request: ("failed", b"crashed"))
    r = SandboxRunner(inbox, outbox, timeout_s=5, poll_s=0.01).parse(b"%PDF-1.7", UploadKind.PDF, 3)
    assert not r.ok and r.error is Reason.UNPARSEABLE and r.kind is UploadKind.PDF
    assert list(inbox.iterdir()) == [] and list(outbox.iterdir()) == []


def test_a_result_of_another_kind_is_unparseable(boxes):
    inbox, outbox = boxes
    png = ParseResult(ok=True, kind=UploadKind.PNG).model_dump_json().encode()
    answer_requests(inbox, outbox, lambda job, upload, request: ("json", png))
    r = SandboxRunner(inbox, outbox, timeout_s=5, poll_s=0.01).parse(b"%PDF-1.7", UploadKind.PDF, 3)
    assert not r.ok and r.error is Reason.UNPARSEABLE


def test_an_answer_that_is_not_a_parse_result_is_unparseable(boxes):
    inbox, outbox = boxes
    answer_requests(inbox, outbox, lambda job, upload, request: ("json", b'{"ok": "maybe"}'))
    r = SandboxRunner(inbox, outbox, timeout_s=5, poll_s=0.01).parse(b"%PDF-1.7", UploadKind.PDF, 3)
    assert not r.ok and r.error is Reason.UNPARSEABLE


def test_no_answer_is_parser_unavailable_and_cleans_up(boxes):
    inbox, outbox = boxes
    started = time.monotonic()
    runner = SandboxRunner(inbox, outbox, timeout_s=0.3, poll_s=0.01)
    r = runner.parse(b"%PDF-1.7", UploadKind.PDF, 3)
    assert not r.ok and r.error is Reason.PARSER_UNAVAILABLE
    assert time.monotonic() - started < 3  # gives up on time, never hangs
    assert list(inbox.iterdir()) == []


def test_an_unwritable_inbox_is_parser_unavailable(tmp_path):
    missing = tmp_path / "no-volume"
    r = SandboxRunner(missing, tmp_path, timeout_s=0.3, poll_s=0.01).parse(b"x", UploadKind.PNG, 1)
    assert not r.ok and r.error is Reason.PARSER_UNAVAILABLE


def test_each_parse_uses_a_new_job_id(boxes):
    inbox, outbox = boxes
    seen = []
    answer_requests(inbox, outbox, lambda job, upload, request: None, seen=seen, count=2)
    runner = SandboxRunner(inbox, outbox, timeout_s=0.5, poll_s=0.01)
    runner.parse(b"%PDF-1.7", UploadKind.PDF, 3)
    runner.parse(b"%PDF-1.7", UploadKind.PDF, 3)
    assert len(seen) == 2 and seen[0] != seen[1]
    assert all(SANDBOX_JOB_ID.fullmatch(job) for job in seen)


def test_sandbox_runner_round_trip_through_rinals_worker(boxes, monkeypatch):
    """The real worker (infra/sandbox/worker.py) running the real parser CLI, without Docker."""
    inbox, outbox = boxes
    root = WORKER_PATH.parents[2]
    paths = [str(root / "services"), str(root / "packages")]
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(paths))
    monkeypatch.setenv("NILEAIR_PARSER_OCR", "off")  # Tesseract is not on the CI runner
    runner = SandboxRunner(inbox, outbox, timeout_s=30, poll_s=0.05)
    with serve_sandbox_jobs(load_worker(WORKER_PATH), inbox, outbox):
        good = runner.parse(clean_receipt_pdf(), UploadKind.PDF, 3)
        junk = runner.parse(b"%PDF-1.4 junk", UploadKind.PDF, 3)
    assert good.ok and "Total EGP 1 700.00" in good.pages[0].visible_text
    assert not junk.ok and junk.error is Reason.UNPARSEABLE
    assert list(inbox.iterdir()) == [] and list(outbox.iterdir()) == []


def test_a_folder_in_place_of_the_answer_is_unparseable(boxes):
    """Review of R-05: an exploited parser can write into the outbox. Whatever it leaves at
    <job>.json, intake neither crashes nor hangs."""
    inbox, outbox = boxes

    def reply(job, upload, request):
        (outbox / f"{job}.json").mkdir()

    answer_requests(inbox, outbox, reply)
    r = SandboxRunner(inbox, outbox, timeout_s=5, poll_s=0.01).parse(b"%PDF-1.7", UploadKind.PDF, 3)
    assert not r.ok and r.error is Reason.UNPARSEABLE


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="named pipes are POSIX only")
def test_a_named_pipe_in_place_of_the_answer_does_not_hang(boxes):
    inbox, outbox = boxes
    answer_requests(inbox, outbox, lambda job, upload, request: os.mkfifo(outbox / f"{job}.json"))
    result = {}
    runner = SandboxRunner(inbox, outbox, timeout_s=5, poll_s=0.01)
    worker = threading.Thread(
        target=lambda: result.update(r=runner.parse(b"%PDF-1.7", UploadKind.PDF, 3)), daemon=True
    )
    worker.start()
    worker.join(10)
    assert not worker.is_alive(), "parse() blocked on a named pipe"
    assert not result["r"].ok and result["r"].error is Reason.UNPARSEABLE
