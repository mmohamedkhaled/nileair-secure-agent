"""Email delivery: Mailpit only (C-10, "nothing real, ever"). Owner: Mansour.

``MailpitSender`` refuses to start unless the SMTP host is the local Mailpit sink, and
refuses any recipient outside the reserved synthetic domains, so a configuration mistake
cannot send a real email. ``Notifier`` adds the one-email-per-case rule on top of whatever
the caller checks.
"""

from __future__ import annotations

import os
import smtplib
import threading
import uuid
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

from contracts.core_services import LimitReached
from contracts.runtime import Env
from notifier.compose import EmailRequest, compose

MAILPIT_HOSTS = frozenset({"mailpit", "localhost", "127.0.0.1"})
# RFC 2606 / 6761 names that can never be a real mailbox.
SYNTHETIC_DOMAINS = (
    ".invalid",
    ".example",
    ".test",
    "@example.com",
    "@example.org",
    "@example.net",
)


class NotSynthetic(ValueError):
    """A recipient that could be a real person."""


class Transport(Protocol):
    def deliver(self, message: EmailMessage) -> None: ...


def check_recipient(address: str) -> None:
    if not address.lower().endswith(SYNTHETIC_DOMAINS):
        raise NotSynthetic("recipient is not a synthetic address")


class MailpitSender:
    def __init__(self, host: str | None = None, port: int | None = None) -> None:
        self.host = host or os.environ.get(Env.MAILPIT_SMTP_HOST, "localhost")
        self.port = port or int(os.environ.get(Env.MAILPIT_SMTP_PORT, "1025"))
        if self.host not in MAILPIT_HOSTS:
            raise ValueError("the notifier sends only to the local Mailpit sink")

    def deliver(self, message: EmailMessage) -> None:
        with smtplib.SMTP(self.host, self.port, timeout=10) as smtp:
            smtp.send_message(message)


@dataclass
class FakeTransport:
    """For tests: keeps the messages instead of sending them."""

    sent: list[EmailMessage] = field(default_factory=list)

    def deliver(self, message: EmailMessage) -> None:
        self.sent.append(message)


class Notifier:
    """Composes and delivers. At most one email per case, whoever asks (C-10)."""

    def __init__(self, transport: Transport) -> None:
        self.transport = transport
        self._sent_cases: set[str] = set()
        self._lock = threading.Lock()

    def send(self, req: EmailRequest) -> str:
        check_recipient(req.to)
        message = compose(req)  # raises on an unknown template before anything is reserved
        with self._lock:
            if req.case_id in self._sent_cases:
                raise LimitReached("one email per case")
            self._sent_cases.add(req.case_id)
        message_id = f"MAIL-{uuid.uuid4().hex[:12]}"
        message["X-NileAir-Message"] = message_id
        self.transport.deliver(message)
        return message_id
