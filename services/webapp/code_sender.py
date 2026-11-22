"""Login-code delivery. Owner: Khaled.

K3's notifier (send_email) is case-scoped, and a passenger logging in has no case yet, so
code delivery sits behind this small interface (open question for Mansour: who sends
login codes?). The SMTP sender talks only to Mailpit, using the K8 settings. The email
holds the code and no link, so it can't be turned into a phishing template.
"""

from __future__ import annotations

import logging
import os
import smtplib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

from contracts.runtime import Env

logger = logging.getLogger(__name__)

SENDER = "NileAir <no-reply@nileair.example>"
SUBJECT = "Your NileAir login code"
BODY = (
    "Your NileAir login code is {code}. It expires in 10 minutes.\n\n"
    "If you didn't ask for this code, you can ignore this email. Nobody can log in "
    "without it.\n"
)


class CodeSender(Protocol):
    def send_code(self, email: str, code: str) -> None: ...


@dataclass
class FakeCodeSender:
    """For tests: records (email, code) instead of sending."""

    sent: list[tuple[str, str]] = field(default_factory=list)

    def send_code(self, email: str, code: str) -> None:
        self.sent.append((email, code))

    def last_code_for(self, email: str) -> str:
        return next(code for to, code in reversed(self.sent) if to == email)


class SmtpCodeSender:
    """Sends the code by SMTP to Mailpit (MAILPIT_SMTP_HOST / MAILPIT_SMTP_PORT, K8)."""

    def __init__(self) -> None:
        self.host = os.environ.get(Env.MAILPIT_SMTP_HOST, "localhost")
        self.port = int(os.environ.get(Env.MAILPIT_SMTP_PORT, "1025"))

    def send_code(self, email: str, code: str) -> None:
        message = EmailMessage()
        message["From"] = SENDER
        message["To"] = email
        message["Subject"] = SUBJECT
        message.set_content(BODY.format(code=code))
        with smtplib.SMTP(self.host, self.port, timeout=10) as smtp:
            smtp.send_message(message)


class BackgroundCodeSender:
    """Sends codes from one background thread, so the request returns at once (DD-107).

    Without it, a code request for an existing PNR waits for SMTP while one for an unknown
    PNR returns immediately, and the response time tells an attacker which PNRs exist.
    The trade-off: a delivery failure is only logged, and the new code still replaces the
    old one. Wrap the real sender with this in production; tests use the fake directly.
    """

    def __init__(self, inner: CodeSender) -> None:
        self.inner = inner
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="code-sender")

    def send_code(self, email: str, code: str) -> None:
        self._pool.submit(self._send, email, code)

    def _send(self, email: str, code: str) -> None:
        try:
            self.inner.send_code(email, code)
        except Exception:
            logger.warning("login code delivery failed")  # no address, no code, no PNR
