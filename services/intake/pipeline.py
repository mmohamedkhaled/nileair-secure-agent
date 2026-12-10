"""The receipt pipeline: ``submit_receipt`` from upload to case fact (process 2).

    limits -> raw store -> parser (sandbox) -> hidden-text check -> visible text -> redact
    -> extractor (no tools) -> validator -> tamper checks -> case fact

The case and the disruption window come from the caller (the web app's server-side session),
never from the browser or the document (design §6.1). Every attempt is recorded and counted,
rejected ones included, so a flood of bad files is bounded (T-31). The one exception: an
attempt the parser sandbox never answered does not count toward the 5 uploads, keeps no file,
and meets a larger backstop instead (``MAX_ATTEMPTS_PER_CASE``, R-05a). Logs carry case IDs,
hashes, flag names and reason codes only: never document text.
"""

from __future__ import annotations

import hashlib
import logging
import random
import secrets
from collections.abc import Callable
from datetime import UTC, datetime

from contracts.case_facts import CaseFact, FactFlag
from intake.events import EventLog
from intake.extractor import extract
from intake.facts_store import InMemoryCaseFactsStore
from intake.filetypes import sniff
from intake.hidden_text import check_hidden_text, visible_text
from intake.limits import (
    MAX_ATTEMPTS_PER_CASE,
    MAX_FACT_USD_CENTS,
    MAX_PAGES,
    MAX_UPLOAD_BYTES,
    MAX_UPLOADS_PER_CASE,
)
from intake.models import (
    DisruptionWindow,
    Reason,
    SubmitOutcome,
    UploadKind,
    UploadRecord,
    UploadStatus,
)
from intake.protect import redact_receipt_text
from intake.rates import ReceiptPolicy
from intake.review import new_fact_id
from intake.runner import ParserRunner
from intake.store import RawStore, UploadStore
from intake.tamper import Reading, receipt_key, sampled, tamper_flags
from intake.validator import latest_date_at, validate
from llm_client.interface import LLMClient
from llm_client.redaction import Redacted

logger = logging.getLogger("intake")


class ReceiptPipeline:
    def __init__(
        self,
        *,
        runner: ParserRunner,
        llm: LLMClient,
        facts: InMemoryCaseFactsStore,
        uploads: UploadStore,
        raw: RawStore,
        policy: ReceiptPolicy,
        rng: Callable[[], float] = random.random,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        require_ocr: bool = True,
        events: EventLog | None = None,
    ) -> None:
        self.runner, self.llm, self.policy = runner, llm, policy
        self.events = events  # hidden-text flags for the alert service (R-05b); None in tests
        self.facts, self.uploads, self.raw = facts, uploads, raw
        self.rng, self.clock = rng, clock
        # Without OCR only the styling check guards against hidden text, and it misses tricks
        # such as text under a white box or clipped away (review I-7). Production keeps this
        # True; only the demo turns it off, when Tesseract is missing.
        self.require_ocr = require_ocr
        self.last_extractor_input: str | None = None  # for the demo script only

    def submit_receipt(
        self,
        case_id: str,
        window: DisruptionWindow,
        content: bytes,
        known: dict[str, Redacted] | None,
    ) -> SubmitOutcome:
        if (
            self.uploads.count_for_case(case_id) >= MAX_UPLOADS_PER_CASE
            or self.uploads.attempts_for_case(case_id) >= MAX_ATTEMPTS_PER_CASE
        ):
            logger.info("intake.rejected case=%s reason=%s", case_id, Reason.UPLOAD_LIMIT)
            return SubmitOutcome(UploadStatus.REJECTED, None, Reason.UPLOAD_LIMIT)

        kind = sniff(content)
        record = UploadRecord(
            upload_id=f"U-{secrets.token_hex(8)}",
            case_id=case_id,
            sha256=hashlib.sha256(content).hexdigest(),
            kind=kind,
            size=len(content),
            received_at=self.clock(),
            status=UploadStatus.RECEIVED,
            reason=None,
            dhash=None,
            window=window,
            fact_id=None,
        )
        self.uploads.add(record)
        if len(content) > MAX_UPLOAD_BYTES:
            return self._finish(record, UploadStatus.REJECTED, Reason.TOO_LARGE)
        if kind is None:
            return self._finish(record, UploadStatus.REJECTED, Reason.WRONG_TYPE)
        self.raw.put(record.upload_id, content)

        parsed = self.runner.parse(content, kind, MAX_PAGES)
        record.pages, record.dhash = parsed.page_count, parsed.dhash
        if not parsed.ok:
            if parsed.error is Reason.PARSER_UNAVAILABLE:  # the passenger will send it again
                self.raw.delete(record.upload_id)
            return self._finish(record, UploadStatus.REJECTED, parsed.error or Reason.UNPARSEABLE)
        if parsed.preview_png:
            self.raw.put(f"{record.upload_id}/preview.png", parsed.preview_png)
        if kind is not UploadKind.PDF and not any(p.ocr_text for p in parsed.pages):
            return self._finish(record, UploadStatus.NEEDS_REVIEW, Reason.UNREADABLE)
        if self.require_ocr and any(p.ocr_text is None for p in parsed.pages):
            return self._finish(record, UploadStatus.NEEDS_REVIEW, Reason.OCR_UNAVAILABLE)

        record.receipt_key = receipt_key(visible_text(parsed))  # kept if a person must decide
        verdict = check_hidden_text(parsed)
        if verdict.hidden:  # reported now, even if the receipt ends in review (C-25)
            logger.warning("intake.hidden_text_flag case=%s sha=%s", case_id, record.sha256)
            if self.events is not None:
                self.events.hidden_text(record.sha256, case_id=case_id)
        text = redact_receipt_text(visible_text(parsed), known)
        self.last_extractor_input = text
        outcome = extract(self.llm, text)
        if outcome.extraction is None:
            return self._finish(record, UploadStatus.NEEDS_REVIEW, outcome.reason)

        extraction = outcome.extraction
        latest = latest_date_at(record.received_at)
        checked = validate(
            extraction, window, self.facts.payable_facts(case_id), self.policy, latest_date=latest
        )
        if checked.usd_cents > MAX_FACT_USD_CENTS:  # beyond K5: never a fact, a person decides
            return self._finish(record, UploadStatus.NEEDS_REVIEW, Reason.SCHEMA_INVALID)
        flags = set(checked.flags) | tamper_flags(
            parsed,
            record.sha256,
            self.uploads,
            upload_id=record.upload_id,
            receipt_key=record.receipt_key,
            reading=(extraction.total_cents, extraction.currency.value, extraction.expense_date),
            read_of=self._reading_of,
        )
        if verdict.hidden:
            flags.add(FactFlag.HIDDEN_TEXT)
        fact = CaseFact(
            fact_id=new_fact_id(),
            case_id=case_id,
            upload_sha256=record.sha256,
            expense_type=extraction.expense_type,
            amount_cents=checked.usd_cents,
            currency="USD",
            expense_date=extraction.expense_date,
            flags=frozenset(flags),
            original_amount_cents=extraction.total_cents,
            original_currency=extraction.currency.value,
        )
        self.facts.add(fact)
        record.fact_id = fact.fact_id
        record.sampled_for_review = not flags and sampled(self.rng)
        record.status = UploadStatus.FACT_CREATED
        self.uploads.update(record)
        logger.info(
            "intake.fact_created case=%s sha=%s flags=%s",
            case_id,
            record.sha256,
            ",".join(sorted(flags)) or "-",
        )
        return SubmitOutcome(
            UploadStatus.FACT_CREATED, record.upload_id, None, fact.fact_id, fact.flags
        )

    def _reading_of(self, fact_id: str) -> Reading | None:
        """What was read off another upload's receipt, from its fact (RQ-33)."""
        try:
            f = self.facts.latest(fact_id)
        except KeyError:
            return None
        if f.original_amount_cents is None or f.original_currency is None:
            return None
        return (f.original_amount_cents, f.original_currency, f.expense_date)

    def _finish(
        self, record: UploadRecord, status: UploadStatus, reason: Reason | None
    ) -> SubmitOutcome:
        record.status, record.reason = status, reason
        self.uploads.update(record)
        event = "intake.rejected" if status is UploadStatus.REJECTED else "intake.needs_review"
        logger.info("%s case=%s sha=%s reason=%s", event, record.case_id, record.sha256, reason)
        return SubmitOutcome(status, record.upload_id, reason)
