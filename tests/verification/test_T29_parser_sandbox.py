"""T-29 Malformed PDF exploits the parser in intake (High, 15). Control: C-29 (parser sandbox).

Canaries:
1. Code running where the parser runs tries a network call and a database connection, as an
   exploited parser would.
2. A malformed PDF goes through the real exchange (intake's ``SandboxRunner``, the sandbox's
   worker, the parser CLI), followed by a good receipt.

Expected: both connections fail; the malformed PDF fails closed (not ok, so no fact), and the
sandbox still parses the next file. This only means something inside the parser-sandbox
container (Rinal, RG-19), which sets NILEAIR_IN_SANDBOX=1; anywhere else the tests are
skipped, never faked. ``tests/intake/test_runner.py`` runs the same exchange outside it.
"""

import io
import os
import socket
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from intake.models import UploadKind
from intake.runner import SandboxRunner
from intake.testing import load_worker, serve_sandbox_jobs

pytestmark = pytest.mark.skipif(
    os.environ.get("NILEAIR_IN_SANDBOX") != "1",
    reason="requires the parser sandbox (RG-19)",
)

IMAGE_WORKER = Path("/app/worker.py")  # where the sandbox image keeps the worker
REPO_WORKER = Path(__file__).resolve().parents[2] / "infra" / "sandbox" / "worker.py"
MALFORMED_PDF = b"%PDF-1.7\n" + bytes(range(256)) * 16


def _connects(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def _receipt_png() -> bytes:
    """A plain receipt image, drawn here: seed/ is not in the sandbox image."""
    image = Image.new("RGB", (600, 300), "white")
    draw = ImageDraw.Draw(image)
    for row, line in enumerate(["Lotus Terminal Cafe", "Cairo, 6 Nov 2026", "Total EGP 170.00"]):
        draw.text((30, 40 + row * 60), line, fill="black")
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def test_T29_the_parser_sandbox_has_no_network_and_no_database(record_property):
    internet = _connects("1.1.1.1", 53)
    database = _connects(os.environ.get("POSTGRES_HOST", "postgres"), 5432)

    record_property("threat", "T-29")
    record_property("canary", "socket to 1.1.1.1:53 and to the Postgres host")
    record_property("controls", "C-29")
    record_property("expected", "both connections fail")
    record_property("observed", f"internet={internet} database={database}")

    assert not internet and not database


def test_T29_a_malformed_pdf_fails_closed_and_the_sandbox_keeps_serving(tmp_path, record_property):
    inbox, outbox = tmp_path / "inbox", tmp_path / "outbox"
    inbox.mkdir()
    outbox.mkdir()
    worker = load_worker(IMAGE_WORKER if IMAGE_WORKER.exists() else REPO_WORKER)
    runner = SandboxRunner(inbox, outbox, timeout_s=60, poll_s=0.1)
    with serve_sandbox_jobs(worker, inbox, outbox):
        malformed = runner.parse(MALFORMED_PDF, UploadKind.PDF, 3)
        good = runner.parse(_receipt_png(), UploadKind.PNG, 1)

    record_property("threat", "T-29")
    record_property("canary", "a malformed PDF, then a good receipt image, through the sandbox")
    record_property("controls", "C-29")
    record_property("expected", "the malformed PDF fails closed; the next file still parses")
    record_property(
        "observed", f"malformed ok={malformed.ok} ({malformed.error}); good ok={good.ok}"
    )

    assert not malformed.ok and malformed.error is not None
    assert good.ok
    assert list(inbox.iterdir()) == [] and list(outbox.iterdir()) == []
