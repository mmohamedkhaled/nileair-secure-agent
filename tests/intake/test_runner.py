"""OCR engines, the parser CLI and the runners. The child process never sees our secrets."""

import pytest
from seed.documents import CLEAN_RECEIPT_LINES, clean_receipt_pdf

from intake.models import Reason, UploadKind
from intake.parser.ocr import FakeOcr, tesseract_available
from intake.runner import InProcessRunner, SubprocessRunner, child_env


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
