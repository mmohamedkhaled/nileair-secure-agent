"""Where alerts go (C-25). Owner: Rinal.

- ``log_sink``: one JSON object per line on stdout, for ``docker compose logs`` and any
  log collector.
- ``MailSink``: a plain-text email to the supervisors' inbox through Mailpit (K8 SMTP
  settings); nothing is ever sent outside the sandbox. The message is built only from the
  alert's fixed fields (rule name, severity, count, key, runbook link), never from event
  text, so no injected string reaches a supervisor this way.
"""

from __future__ import annotations

import json
import os
import smtplib
import sys
from email.message import EmailMessage

from alerts.engine import Alert
from contracts.runtime import Env

FROM = "alerts@nileair.example.invalid"


def log_sink(alert: Alert, stream=None) -> None:
    record = {
        "event": "nileair.alert",
        "rule": alert.rule,
        "severity": alert.severity.value,
        "key": alert.key,
        "count": alert.count,
        "window_minutes": alert.window_minutes,
        "at": alert.at.isoformat(),
        "runbook": alert.runbook,
    }
    print(json.dumps(record), file=stream or sys.stdout, flush=True)


class MailSink:
    def __init__(self, host: str | None = None, port: int | None = None, to: str | None = None):
        self.host = host or os.environ.get(Env.MAILPIT_SMTP_HOST, "localhost")
        self.port = port or int(os.environ.get(Env.MAILPIT_SMTP_PORT, "1025"))
        self.to = to or os.environ.get(Env.ALERT_SMTP_TO, "supervisors@nileair.example.invalid")

    def message(self, alert: Alert) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = FROM
        msg["To"] = self.to
        msg["Subject"] = f"[NileAir {alert.severity.upper()}] {alert.rule}"
        msg.set_content(
            f"{alert.line()}\n\nAt: {alert.at.isoformat()}\n"
            "Open the staff dashboard's audit view for details. If agent actions must stop "
            "now, a supervisor engages the kill switch.\n"
        )
        return msg

    def __call__(self, alert: Alert) -> None:
        with smtplib.SMTP(self.host, self.port, timeout=10) as smtp:
            smtp.send_message(self.message(alert))
