"""SMTP code delivery: Mailpit host and port from K8; the email holds the code and no link."""

from webapp import code_sender
from webapp.code_sender import SmtpCodeSender


class RecordingSMTP:
    instances = []

    def __init__(self, host, port, timeout):
        self.host, self.port, self.timeout, self.messages = host, port, timeout, []
        RecordingSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def send_message(self, message):
        self.messages.append(message)


def test_sends_to_mailpit_from_the_k8_settings(monkeypatch):
    monkeypatch.setenv("MAILPIT_SMTP_HOST", "mailpit")
    monkeypatch.setenv("MAILPIT_SMTP_PORT", "2025")
    monkeypatch.setattr(code_sender.smtplib, "SMTP", RecordingSMTP)
    SmtpCodeSender().send_code("layla.haddad@example.invalid", "123456")
    smtp = RecordingSMTP.instances[-1]
    assert (smtp.host, smtp.port) == ("mailpit", 2025)
    message = smtp.messages[0]
    assert message["To"] == "layla.haddad@example.invalid"
    body = message.get_content()
    assert "123456" in body
    assert "http" not in body.lower()  # no link to follow
