"""Anti-forgery tokens for every form (C-32). Owner: Khaled.

Every POST must carry a token that is an HMAC of this browser's device ID under a server
key. A forged cross-site request fails twice over: the browser doesn't send the
SameSite=Strict device cookie, and the attacker can't compute the HMAC without the key.

Login and guest forms are protected too (DD-73): without that, an attacker's page could
silently log a victim's browser into the attacker's own case, and whatever the victim
typed would land in the attacker's case memory.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

FIELD = "csrf_token"


class Csrf:
    def __init__(self) -> None:
        self._key = secrets.token_bytes(32)

    def token(self, device: str) -> str:
        return hmac.new(self._key, f"csrf:{device}".encode(), hashlib.sha256).hexdigest()

    def valid(self, device: str | None, token: str | None) -> bool:
        if not device or not token:
            return False
        return hmac.compare_digest(self.token(device), token)
