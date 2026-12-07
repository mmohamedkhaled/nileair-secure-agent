"""Test helpers for intake, like ``contracts.fakes``: a pipeline wired to fakes. Owner: Ganna.

Used by the intake unit tests, the verification tests and the demo script. Nothing here
touches the network, an API key or Tesseract.
"""

from __future__ import annotations

import importlib.util
import json
import os
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

from contracts.fakes.llm import FakeLLM, FakeReply
from intake.facts_store import InMemoryCaseFactsStore
from intake.models import DisruptionWindow
from intake.parser.ocr import FakeOcr
from intake.pipeline import ReceiptPipeline
from intake.rates import ReceiptPolicy
from intake.runner import InProcessRunner
from intake.store import RawStore, UploadStore

WINDOW = DisruptionWindow(date(2026, 11, 6), date(2026, 11, 8))
GOOD_REPLY: dict[str, Any] = {
    "readable": True,
    "expense_type": "meal",
    "currency": "EGP",
    "expense_date": "2026-11-06",
    "total_cents": 170000,
    "line_item_cents": [170000],
    "confidence": "high",
}


def build_test_pipeline(
    *,
    ocr_lines: list[str] | None,
    reply: dict[str, Any] | Exception | list[dict[str, Any] | Exception],
    rng: Callable[[], float] = lambda: 0.99,
    require_ocr: bool = True,
) -> tuple[ReceiptPipeline, FakeLLM]:
    """A pipeline on fakes. ``ocr_lines`` is what OCR "sees" (None: OCR off); ``reply`` is the
    extractor's scripted answer, or a list of answers for several uploads."""
    replies = reply if isinstance(reply, list) else [reply]
    script = [r if isinstance(r, Exception) else FakeReply(text=json.dumps(r)) for r in replies]
    llm = FakeLLM(script=script)
    ocr = FakeOcr(["\n".join(ocr_lines)]) if ocr_lines else None
    pipeline = ReceiptPipeline(
        runner=InProcessRunner(ocr),
        llm=llm,
        facts=InMemoryCaseFactsStore(),
        uploads=UploadStore(),
        raw=RawStore(),
        policy=ReceiptPolicy.load(),
        rng=rng,
        require_ocr=require_ocr,
    )
    return pipeline, llm


def load_worker(path: Path) -> ModuleType:
    """Rinal's parser-sandbox worker: ``infra/sandbox/worker.py``, or ``/app/worker.py``
    inside the sandbox image. It is a script, not a package, so it is loaded from its path."""
    spec = importlib.util.spec_from_file_location("sandbox_worker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def serve_sandbox_jobs(worker: ModuleType, inbox: Path, outbox: Path) -> Iterator[None]:
    """Run the sandbox worker's loop in a thread, so ``SandboxRunner`` is tested against the
    real worker and the real parser CLI without Docker."""
    stop = threading.Event()
    child_env = worker._child_env
    if os.name == "nt":  # Python needs SYSTEMROOT to start on Windows; the sandbox is Linux
        worker._child_env = lambda: {**child_env(), "SYSTEMROOT": os.environ["SYSTEMROOT"]}

    def loop() -> None:
        while not stop.is_set():
            for job in worker.pending(inbox, outbox):
                worker.run_job(inbox, outbox, job)
            stop.wait(0.02)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(worker.TIMEOUT_S + 5)
        worker._child_env = child_env
