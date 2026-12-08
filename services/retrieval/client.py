"""The gateway's client for svc-retrieval's search door (R-01; updates RG-16). Owner: Ganna.

``HttpRetrieval`` is a drop-in for K4 ``Retrieval``: in Compose, Khalil's gateway passes
``HttpRetrieval.from_env()`` where tests and the one-process demo pass a ``SearchService``.

It raises ``RetrievalUnavailable`` when retrieval cannot be reached, refuses the call, or
answers anything that is not a valid ``SearchResult``. A reply with two partner chunks is
refused here too (K4 validates it), so a compromised retrieval service still cannot break
C-7. The gateway turns any exception from a tool into a refused call (INTERNAL_ERROR), so
the agent never reads a half-answer.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from urllib.parse import urlsplit

from pydantic import ValidationError

from contracts.retrieval import TOP_K, SearchResult
from contracts.runtime import read_secret

URL_ENV = "NILEAIR_RETRIEVAL_URL"
DEFAULT_URL = "http://svc-retrieval:8000"
CALLER_KEY_SECRET = "retrieval_caller_key"  # noqa: S105 - a file name, not a secret
TIMEOUT_S = 10.0
MAX_REPLY_BYTES = 64 * 1024  # four chunks of at most 4,000 characters each, as JSON

Send = Callable[[urllib.request.Request, float], tuple[int, bytes]]
logger = logging.getLogger("gateway")


class RetrievalUnavailable(RuntimeError):
    """Retrieval could not answer with a valid result. Carries no document text."""


def _urlopen(request: urllib.request.Request, timeout: float) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310 - http(s) only, checked in __init__
            return resp.status, resp.read(MAX_REPLY_BYTES)
    except urllib.error.HTTPError as e:
        return e.code, b""


class HttpRetrieval:
    def __init__(
        self, base_url: str, caller_key: str, *, timeout_s: float = TIMEOUT_S, send: Send = _urlopen
    ) -> None:
        if urlsplit(base_url).scheme not in ("http", "https"):
            raise ValueError("retrieval URL must be http or https")
        self.url = base_url.rstrip("/") + "/v1/search"
        self.caller_key, self.timeout_s, self.send = caller_key, timeout_s, send

    @classmethod
    def from_env(cls) -> HttpRetrieval:
        """URL from ``NILEAIR_RETRIEVAL_URL``, key from the K8 secret ``retrieval_caller_key``."""
        return cls(os.environ.get(URL_ENV, DEFAULT_URL), read_secret(CALLER_KEY_SECRET))

    def search(self, query: str, k: int = TOP_K) -> SearchResult:
        request = urllib.request.Request(  # noqa: S310 - http(s) only, checked in __init__
            self.url,
            data=json.dumps({"query": query, "k": k}).encode(),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.caller_key}",
            },
        )
        try:
            status, data = self.send(request, self.timeout_s)
        except OSError as e:  # URLError and timeouts are OSErrors
            raise _unavailable(type(e).__name__) from e
        if status != 200:  # 401 means the two sides hold different caller keys
            raise _unavailable(f"http_{status}")
        try:
            return SearchResult.model_validate_json(data)
        except ValidationError as e:  # includes a forged second partner chunk (C-7)
            raise _unavailable("bad_reply") from e


def _unavailable(cause: str) -> RetrievalUnavailable:
    """Log why (never the key or the query), for the error the gateway will refuse on."""
    logger.warning("gateway.retrieval_unavailable cause=%s", cause)
    return RetrievalUnavailable(f"retrieval unavailable: {cause}")
