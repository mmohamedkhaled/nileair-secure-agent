"""The web app's client for svc-intake's receipt door (R-01, RG-01). Owner: Ganna.

``HttpReceiptIntake`` is a drop-in for the web app's ``ReceiptIntake`` Protocol, so Khaled's
``webapp/main.py`` passes ``HttpReceiptIntake.from_env()`` where tests pass a pipeline.

It never raises. If intake cannot be reached, is slow, refuses the call or answers anything
but an outcome, the passenger is told to try again in a few minutes (``parser_unavailable``),
which is the truth: nothing was recorded, so nothing counts against their uploads.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from urllib.parse import urlsplit

from contracts.runtime import read_secret
from intake.models import DisruptionWindow, Reason, SubmitOutcome, UploadStatus
from intake.wire import decode_outcome, encode_request
from llm_client.redaction import Redacted

URL_ENV = "NILEAIR_INTAKE_URL"
DEFAULT_URL = "http://svc-intake:8000"
CALLER_KEY_SECRET = "intake_caller_key"  # noqa: S105 - a file name, not a secret
TIMEOUT_S = 75.0  # the sandbox may take 40 s and the extractor 30 s
MAX_REPLY_BYTES = 64 * 1024

# (request, timeout) -> (HTTP status, body). Tests pass one that calls a TestClient.
Send = Callable[[urllib.request.Request, float], tuple[int, bytes]]
logger = logging.getLogger("webapp")


def _urlopen(request: urllib.request.Request, timeout: float) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310 - http(s) only, checked in __init__
            return resp.status, resp.read(MAX_REPLY_BYTES)
    except urllib.error.HTTPError as e:
        return e.code, b""


class HttpReceiptIntake:
    def __init__(
        self, base_url: str, caller_key: str, *, timeout_s: float = TIMEOUT_S, send: Send = _urlopen
    ) -> None:
        if urlsplit(base_url).scheme not in ("http", "https"):
            raise ValueError("intake URL must be http or https")
        self.url = base_url.rstrip("/") + "/v1/receipts"
        self.caller_key, self.timeout_s, self.send = caller_key, timeout_s, send

    @classmethod
    def from_env(cls) -> HttpReceiptIntake:
        """URL from ``NILEAIR_INTAKE_URL``, key from the K8 secret ``intake_caller_key``."""
        return cls(os.environ.get(URL_ENV, DEFAULT_URL), read_secret(CALLER_KEY_SECRET))

    def submit_receipt(
        self,
        case_id: str,
        window: DisruptionWindow,
        content: bytes,
        known: dict[str, Redacted] | None,
    ) -> SubmitOutcome:
        request = urllib.request.Request(  # noqa: S310 - http(s) only, checked in __init__
            self.url,
            data=encode_request(case_id, window, content, known),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.caller_key}",
            },
        )
        try:
            status, data = self.send(request, self.timeout_s)
        except OSError as e:  # URLError and timeouts are OSErrors
            return self._unavailable(case_id, type(e).__name__)
        if status != 200:  # 401 means the two sides hold different caller keys
            return self._unavailable(case_id, f"http_{status}")
        try:
            return decode_outcome(json.loads(data))
        except ValueError:
            return self._unavailable(case_id, "bad_reply")

    @staticmethod
    def _unavailable(case_id: str, cause: str) -> SubmitOutcome:
        """Log why (never the key or the file), and tell the passenger to try again."""
        logger.warning("webapp.intake_unavailable case=%s cause=%s", case_id, cause)
        return SubmitOutcome(UploadStatus.REJECTED, None, Reason.PARSER_UNAVAILABLE)
