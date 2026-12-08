"""PII masking for the staff dashboard (C-36, T-35). Owner: Mansour.

Supervisors can open any case, but they see the passenger's name, email and booking
reference masked until they give a reason, which is logged. The audit view is masked for
everyone except a supervisor who has given a reason. Masking is applied to free text too
(transcripts, approval reasons, audit arguments): the case's own name, email and PNR are
replaced, then any email address or phone number.
"""

from __future__ import annotations

import re

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}")
_PHONE = re.compile(r"\+?\d[\d\s().\-]{5,}\d")
_PNR = re.compile(r"\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6}\b")


def mask_name(name: str) -> str:
    return " ".join(w[:1] + "*" * max(1, len(w) - 1) for w in name.split())


def mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain.rsplit('.', 1)[-1] if domain else ''}"


def mask_pnr(pnr: str) -> str:
    return pnr[:2] + "*" * (len(pnr) - 2)


def mask_text(text: str, *, names: tuple[str, ...] = (), emails: tuple[str, ...] = (),
              pnrs: tuple[str, ...] = ()) -> str:  # fmt: skip
    for email in emails:
        if email:
            text = text.replace(email, mask_email(email))
    for name in names:
        for part in sorted(set(name.split()), key=len, reverse=True):
            if len(part) >= 2:
                text = re.sub(rf"\b{re.escape(part)}\b", mask_name(part), text, flags=re.I)
    for pnr in pnrs:
        if pnr:
            text = text.replace(pnr, mask_pnr(pnr))
    text = _EMAIL.sub(lambda m: mask_email(m.group(0)), text)
    text = _PHONE.sub(
        lambda m: (
            m.group(0)[:2] + "***" if sum(c.isdigit() for c in m.group(0)) >= 7 else m.group(0)
        ),
        text,
    )  # noqa: E501
    return _PNR.sub(lambda m: mask_pnr(m.group(0)), text)
