"""Staff receipt review (RG-12): what Mansour's dashboard calls. Not part of K5.

``staff_id`` must come from the dashboard's authenticated session, never from agent or
passenger input. These are receipt-review decisions on facts in D2; supervisor approvals of
case totals stay in D5 (C-8, C-35). Every decision is a new fact version, logged without
any document text.
"""

from __future__ import annotations

import logging
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from contracts.case_facts import CaseFact, FactFlag
from contracts.tool_calls import ExpenseType
from intake.facts_store import InMemoryCaseFactsStore
from intake.models import Reason, UploadStatus
from intake.rates import ReceiptPolicy
from intake.schema import Confidence, Currency, ReceiptExtraction
from intake.store import RawStore, UploadStore
from intake.tamper import ReceiptId, same_receipt
from intake.validator import cap_room, latest_date_at, validate

logger = logging.getLogger("intake")
_STAFF_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_REASON_CODE = re.compile(r"^[a-z_]{1,40}$")


@dataclass(frozen=True)
class ReviewItem:
    upload_id: str
    case_id: str
    sha256: str  # the same value on two items means the same file
    fact_id: str | None
    flags: frozenset[FactFlag]
    reason: Reason | None
    received_at: datetime
    sampled: bool


def new_fact_id() -> str:
    return f"F-{secrets.token_hex(8)}"


def _staff(staff_id: str) -> str:
    if not _STAFF_ID.fullmatch(staff_id):
        raise ValueError("invalid staff ID")
    return staff_id


class ReceiptReview:
    def __init__(
        self,
        facts: InMemoryCaseFactsStore,
        uploads: UploadStore,
        raw: RawStore,
        policy: ReceiptPolicy,
        clock: Callable[[], datetime],
    ) -> None:
        self.facts, self.uploads, self.raw = facts, uploads, raw
        self.policy, self.clock = policy, clock

    def review_queue(self) -> list[ReviewItem]:
        items = []
        for record in sorted(self.uploads.all(), key=lambda r: r.received_at):
            if record.fact_id is not None:
                fact = self.facts.latest(record.fact_id)
                flagged = bool(fact.flags) and FactFlag.DECLINED not in fact.flags
                spot_check = record.sampled_for_review and not fact.flags and not fact.decided_by
                if not (flagged or spot_check):
                    continue
                flags, reason = fact.flags, None
            elif record.status is UploadStatus.NEEDS_REVIEW:
                flags, reason = frozenset(), record.reason
            else:
                continue
            items.append(
                ReviewItem(
                    upload_id=record.upload_id,
                    case_id=record.case_id,
                    sha256=record.sha256,
                    fact_id=record.fact_id,
                    flags=flags,
                    reason=reason,
                    received_at=record.received_at,
                    sampled=record.sampled_for_review,
                )
            )
        return items

    def preview(self, upload_id: str) -> bytes | None:
        """The parser's re-encoded PNG of page 1 (C-11), never the raw PDF."""
        return self.raw.get(f"{upload_id}/preview.png")

    def approve(self, fact_id: str, staff_id: str, amount_cents: int | None = None) -> CaseFact:
        staff = _staff(staff_id)
        fact = self.facts.latest(fact_id)
        if FactFlag.DECLINED in fact.flags:
            raise ValueError("a declined fact cannot be approved")
        amount = fact.amount_cents if amount_cents is None else amount_cents
        if not 0 <= amount <= fact.amount_cents:
            raise ValueError("approval can only keep or lower the amount")
        others = [f for f in self.facts.payable_facts(fact.case_id) if f.fact_id != fact_id]
        room = cap_room(fact.expense_type, fact.expense_date, others, self.policy)
        if room is not None and amount > room:  # an approval never takes a day past its cap
            raise ValueError(f"over the cap: at most {max(room, 0)} cents can be approved")
        if self._copy_is_payable(fact):
            raise ValueError("a copy of this receipt is already payable: decline that one first")
        return self._decide(fact, staff, frozenset(), amount, "approve", None)

    def _copy_is_payable(self, fact: CaseFact) -> bool:
        """A copy of this receipt (``tamper.same_receipt``: the same file or the same digits)
        is already payable in any case. One receipt is paid once (Khalil, PR #2). A receipt
        that only looks like another (one shop's layout) can be approved (RQ-33)."""
        mine = next((r for r in self.uploads.all() if r.fact_id == fact.fact_id), None)
        me = mine if mine is not None else ReceiptId(fact.upload_sha256, None, None)
        for other in self.uploads.all():
            if other.fact_id is None or other.fact_id == fact.fact_id:
                continue
            if same_receipt(me, other) and not self.facts.latest(other.fact_id).flags:
                return True
        return False

    def _reading(self, fact_id: str) -> tuple | None:
        f = self.facts.latest(fact_id)
        return (f.original_amount_cents, f.original_currency, f.expense_date)

    def decline(self, fact_id: str, staff_id: str, reason_code: str) -> CaseFact:
        staff = _staff(staff_id)
        if not _REASON_CODE.fullmatch(reason_code):
            raise ValueError("invalid reason code")
        fact = self.facts.latest(fact_id)
        return self._decide(
            fact, staff, frozenset({FactFlag.DECLINED}), fact.amount_cents, "decline", reason_code
        )

    def enter_fact(
        self,
        upload_id: str,
        staff_id: str,
        expense_type: ExpenseType,
        amount_cents: int,
        currency: Currency,
        expense_date: date,
    ) -> CaseFact:
        """For an upload with no fact (unreadable photo, extractor outage). Caps still apply."""
        staff = _staff(staff_id)
        record = self.uploads.get(upload_id)
        if record is None or record.status is not UploadStatus.NEEDS_REVIEW or record.fact_id:
            raise ValueError("only an upload waiting for review without a fact")
        extraction = ReceiptExtraction(
            readable=True,
            expense_type=expense_type,
            currency=currency,
            expense_date=expense_date,
            total_cents=amount_cents,
            line_item_cents=[amount_cents],
            confidence=Confidence.HIGH,
        )
        checked = validate(
            extraction,
            record.window,
            self.facts.payable_facts(record.case_id),
            self.policy,
            latest_date=latest_date_at(record.received_at),
        )
        flags = set(checked.flags)
        reading = (amount_cents, currency.value, expense_date)
        if any(  # the same receipt already became a fact: never pay it twice (review I-2)
            other.upload_id != upload_id
            and other.fact_id
            # The pipeline's rule (C-34, RQ-33), and more: an upload waiting for a person is
            # often an unreadable photo, whose image is far from a scan of the same receipt.
            # So a fact that reads the same is flagged too; staff are already looking.
            and (same_receipt(record, other) or self._reading(other.fact_id) == reading)
            for other in self.uploads.all()
        ):
            flags.add(FactFlag.DUPLICATE)
        fact = CaseFact(
            fact_id=new_fact_id(),
            case_id=record.case_id,
            upload_sha256=record.sha256,
            expense_type=expense_type,
            amount_cents=checked.usd_cents,
            currency="USD",
            expense_date=expense_date,
            flags=frozenset(flags),
            original_amount_cents=amount_cents,
            original_currency=currency.value,
            decided_by=staff,
            decided_at=self.clock(),
        )
        self.facts.add(fact)
        record.fact_id, record.status = fact.fact_id, UploadStatus.FACT_CREATED
        self.uploads.update(record)
        logger.info("intake.review_decision action=enter fact=%s staff=%s", fact.fact_id, staff)
        return fact

    def _decide(self, fact: CaseFact, staff: str, flags: frozenset[FactFlag], amount: int,
                action: str, reason_code: str | None) -> CaseFact:  # fmt: skip
        new = CaseFact.model_validate(
            {
                **fact.model_dump(),
                "flags": flags,
                "amount_cents": amount,
                "decided_by": staff,
                "decided_at": self.clock(),
            }
        )
        self.facts.replace(new)
        logger.info(
            "intake.review_decision action=%s fact=%s staff=%s reason=%s",
            action,
            fact.fact_id,
            staff,
            reason_code,
        )
        return new
