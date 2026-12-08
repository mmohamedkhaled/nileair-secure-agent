"""svc-booking's client for svc-notify (4.3 -> 4.4). Owner: Mansour.

In Compose only svc-notify is on the ``mail`` network, so the booking service sends the
email request over HTTP. The request carries the shared caller key (a K8 secret mounted into
svc-booking and svc-notify only); the notifier refuses any request without it, so another
container on the backend network cannot send email.
"""

from __future__ import annotations

import json
import urllib.request

from notifier.compose import EmailRequest

NOTIFY_CALLER_SECRET = "notify_caller_key"  # noqa: S105 (a file name)


class HttpNotifier:
    def __init__(self, base_url: str, key: str, timeout: float = 10.0) -> None:
        if not base_url.startswith("http://svc-notify") and not base_url.startswith(
            "http://127.0.0.1"
        ):
            raise ValueError("the notifier runs only on the internal network")
        self.url = base_url.rstrip("/") + "/v1/send"
        self.key, self.timeout = key, timeout

    def send(self, req: EmailRequest) -> str:
        data = req.model_dump_json().encode()
        request = urllib.request.Request(  # noqa: S310 (fixed internal http URL, checked above)
            self.url,
            data=data,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as resp:  # noqa: S310
            return json.loads(resp.read())["message_id"]
