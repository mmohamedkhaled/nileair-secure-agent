"""Test helpers for intake, like ``contracts.fakes``: a pipeline wired to fakes. Owner: Ganna.

Used by the intake unit tests, the verification tests and the demo script. Nothing here
touches the network, an API key or Tesseract.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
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
