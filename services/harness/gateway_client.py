"""The harness's client for svc-gateway: K2 over ``POST /v1/tool-calls``. Owner: Khaled.

Added 8 Dec 2026 for the Compose run: the harness runs inside svc-webapp and the gateway in
its own container (M1: only the harness reaches the gateway; Compose's backend network).
``HttpGateway`` fits the harness's ``Gateway`` Protocol, so ``webapp/main.py`` passes it where
tests pass a gateway object. A gateway that cannot be reached, or answers anything but a
K2 response, is a tool error with ``internal error``: the harness counts those and hands the
case to a person after three (C-14), and never sees a half-answer.
"""

from __future__ import annotations

import logging
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from urllib.parse import urlsplit

from pydantic import ValidationError

from contracts.tool_calls import DenyReason, ToolCallRequest, ToolCallResponse, ToolCallStatus

URL_ENV = "NILEAIR_GATEWAY_URL"
DEFAULT_URL = "http://svc-gateway:8000"
TIMEOUT_S = 30.0
MAX_REPLY_BYTES = 256 * 1024

Send = Callable[[urllib.request.Request, float], tuple[int, bytes]]
logger = logging.getLogger("harness")


def _urlopen(request: urllib.request.Request, timeout: float) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310 - http(s) only, checked in __init__
            return resp.status, resp.read(MAX_REPLY_BYTES)
    except urllib.error.HTTPError as e:
        return e.code, b""


class HttpGateway:
    def __init__(self, base_url: str, *, timeout_s: float = TIMEOUT_S, send: Send = _urlopen):
        if urlsplit(base_url).scheme not in ("http", "https"):
            raise ValueError("gateway URL must be http or https")
        self.url = base_url.rstrip("/") + "/v1/tool-calls"
        self.timeout_s, self.send = timeout_s, send

    @classmethod
    def from_env(cls) -> HttpGateway:
        return cls(os.environ.get(URL_ENV, DEFAULT_URL))

    def call(self, req: ToolCallRequest) -> ToolCallResponse:
        request = urllib.request.Request(  # noqa: S310 - http(s) only, checked in __init__
            self.url, data=req.model_dump_json().encode(), method="POST",
            headers={"Content-Type": "application/json"},
        )  # fmt: skip
        try:
            status, data = self.send(request, self.timeout_s)
        except OSError as e:
            return self._error(type(e).__name__)
        if status != 200:
            return self._error(f"http_{status}")
        try:
            return ToolCallResponse.model_validate_json(data)
        except ValidationError:
            return self._error("bad_reply")

    @staticmethod
    def _error(cause: str) -> ToolCallResponse:
        """Log why (never the token or the arguments); the harness sees a tool error."""
        logger.warning("harness.gateway_unavailable cause=%s", cause)
        return ToolCallResponse(status=ToolCallStatus.ERROR, reason=DenyReason.INTERNAL_ERROR,
                                audit_id="none")  # fmt: skip
