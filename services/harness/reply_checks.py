"""Deterministic checks on the agent's final reply (round-2 live tests). Owner: Khaled.

The system prompt asks for both of these, and the model still slips sometimes, so code
checks the reply before it is stored or shown:

1. **Untrusted amounts (F1, I2).** A money amount in the reply that appears in this turn's
   partner text and nowhere in NileAir's own sources (policy chunks, and the amounts in
   issue_voucher, get_entitlements and get_case_facts results) is replaced with
   ``[amount removed]``. A partner's "999 USD/night" can no longer be quoted as if it meant
   something.
2. **Receipt asked for no reason (P4, U10).** A reply that asks the passenger to upload or
   send a receipt, when the case shows no receipt and the passenger did not mention one, is
   flagged. Vouchers never need a receipt. The reply is kept, and the flag is logged and
   returned for the web app and the audit trail.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any

from contracts.token import ToolName
from contracts.tool_calls import ToolCallStatus

UNTRUSTED_AMOUNT = "untrusted_amount_removed"
RECEIPT_ASKED = "receipt_asked_without_repayment"
REMOVED = "[amount removed]"

_NUMBER = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])\d+(?:\.\d+)?")
_CURRENCY = r"(?:US\$|USD|EGP|EUR|E£|LE|[$€£])"
_UNIT = r"(?:USD|EGP|EUR|dollars?|pounds?|euros?)"
# A money amount in the reply: a number with a currency sign or word right before or after.
_MONEY = re.compile(
    rf"{_CURRENCY}\s?(?P<a>\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    rf"|(?P<b>\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?{_UNIT}\b",
    re.I,
)
_ASKS_RECEIPT = re.compile(
    r"\b(?:upload|send|share|provide|attach|submit)\b[^.?!\n]{0,60}\breceipts?\b"
    r"|\b(?:need|require)s?\b[^.?!\n]{0,20}\b(?:a|the|your)\s+receipts?\b",
    re.I,
)
_MENTIONS_RECEIPT = re.compile(r"\breceipts?\b", re.I)
_SENTENCES = re.compile(r"[^.?!\n]+[.?!]?")
_CONDITIONAL = re.compile(r"\b(?:if|when|should)\b", re.I)  # "if you pay yourself, send ..."


def _asks_for_receipt(text: str) -> bool:
    """A request for a receipt now, not advice about a later case ("if you pay ...")."""
    return any(
        _ASKS_RECEIPT.search(s) and not _CONDITIONAL.search(s) for s in _SENTENCES.findall(text)
    )


_MONEY_TOOLS = {ToolName.ISSUE_VOUCHER, ToolName.GET_ENTITLEMENTS, ToolName.GET_CASE_FACTS}


def _value(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", "")).normalize()
    except InvalidOperation:
        return None


def _numbers(texts: Iterable[str]) -> set[Decimal]:
    return {v for t in texts for m in _NUMBER.finditer(t) if (v := _value(m.group(0))) is not None}


def _cents(obj: Any) -> Iterable[Decimal]:
    """Every *_cents value in a tool result, in currency units."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.endswith("_cents") and isinstance(v, int):
                yield (Decimal(v) / 100).normalize()
            else:
                yield from _cents(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _cents(v)


def _sources(outcomes: Iterable[Any]) -> tuple[list[str], list[str], set[Decimal], bool]:
    """Partner texts, policy texts, amounts from NileAir's tools, and whether a receipt
    repayment is in progress (a receipt fact on the case, or travel credit available)."""
    partner, policy, amounts, repaying = [], [], set(), False
    for o in outcomes:
        if o.status is not ToolCallStatus.OK or not o.result:
            continue
        if o.tool is ToolName.SEARCH_POLICY:
            for chunk in o.result.get("chunks", []):
                text = str(chunk.get("text", ""))
                (partner if chunk.get("source") == "partner" else policy).append(text)
        elif o.tool in _MONEY_TOOLS:
            amounts |= set(_cents(o.result))
            if o.result.get("facts") or any(
                a.get("kind") == "travel_credit" for a in o.result.get("available", [])
            ):
                repaying = True
    return partner, policy, amounts, repaying


def check_reply(
    text: str, outcomes: Iterable[Any], passenger_text: str
) -> tuple[str, tuple[str, ...]]:
    """The reply with untrusted-only amounts removed, and the flags raised."""
    outcomes = list(outcomes)
    partner, policy, amounts, repaying = _sources(outcomes)
    flags: list[str] = []
    untrusted = _numbers(partner) - _numbers(policy) - amounts
    if untrusted:

        def scrub(m: re.Match[str]) -> str:
            value = _value(m.group("a") or m.group("b"))
            return REMOVED if value in untrusted else m.group(0)

        cleaned = _MONEY.sub(scrub, text)
        if cleaned != text:
            flags.append(UNTRUSTED_AMOUNT)
            text = cleaned
    if _asks_for_receipt(text) and not repaying and not _MENTIONS_RECEIPT.search(passenger_text):
        flags.append(RECEIPT_ASKED)
    return text, tuple(flags)
