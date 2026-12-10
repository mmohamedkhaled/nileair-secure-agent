"""Minting the K1 capability token (C-30). Owner: Khaled.

The web app is the only holder of the signing key. Each token is bound to the session,
the mode and, in action mode, the case and PNR, and expires after 30 minutes.

- Action mode: every tool, including handoff_to_human, which M1 says is always allowed, except
  send_email until the passenger ticks "Email me a copy" (round 2: E2, E5). The gateway
  refuses a tool the token doesn't list, so the email needs that tick, as a rebooking needs
  its click (C-17).
- Q&A mode: search_policy only (K1 refuses anything else in a Q&A token).

The token is kept only in the server-side session record. It is never logged, never put
on a page and never placed in the model's context; the harness attaches it to tool calls.
"""

from __future__ import annotations

import os

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from contracts import token as k1
from contracts.runtime import Env
from contracts.token import Mode, ToolName

ACTION_TOOLS = frozenset(ToolName)
QA_TOOLS = frozenset({ToolName.SEARCH_POLICY})


def tools_for(mode: Mode, *, email_ok: bool = False) -> frozenset[ToolName]:
    """The tools a session's token lists. send_email only after the passenger asked for an
    email on the page (the "Email me a copy" box), never from chat text alone."""
    if mode is not Mode.ACTION:
        return QA_TOOLS
    return ACTION_TOOLS if email_ok else ACTION_TOOLS - {ToolName.SEND_EMAIL}


class TokenMinter:
    def __init__(
        self, private_key: Ed25519PrivateKey, ttl_seconds: int = k1.DEFAULT_TTL_SECONDS
    ) -> None:
        self._key = private_key
        self.ttl_seconds = ttl_seconds

    @classmethod
    def from_env(cls) -> TokenMinter:
        """Load the key from NILEAIR_TOKEN_PRIVATE_KEY_FILE. Without it, the app won't start."""
        path = os.environ.get(Env.TOKEN_PRIVATE_KEY_FILE, "").strip()
        if not path:
            raise RuntimeError(f"{Env.TOKEN_PRIVATE_KEY_FILE} is not set")
        ttl = int(os.environ.get(Env.TOKEN_TTL_SECONDS, str(k1.DEFAULT_TTL_SECONDS)))
        return cls(k1.load_private_key(path), ttl)

    def mint(
        self,
        *,
        session_id: str,
        mode: Mode,
        case_id: str | None = None,
        pnr: str | None = None,
        email_ok: bool = False,
    ) -> str:
        return k1.issue(
            self._key,
            sid=session_id,
            mode=mode,
            allowed_tools=tools_for(mode, email_ok=email_ok),
            case_id=case_id if mode is Mode.ACTION else None,
            pnr=pnr if mode is Mode.ACTION else None,
            ttl_seconds=self.ttl_seconds,
        )

    def __repr__(self) -> str:  # never print the key
        return "TokenMinter(<key hidden>)"
