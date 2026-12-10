"""K1 - Capability token. Provider: Khaled. Consumer: Khalil (gateway).

Status: in force since the freeze on Fri 20 Nov 2026.

The web app (process 1) issues an EdDSA (Ed25519) signed token per session. It travels
web app -> harness -> gateway and is never placed in the model's context (C-1/C-3): the
harness attaches it to tool calls itself. The gateway holds only the public key.

Wire format: ``base64url(claims_json) + "." + base64url(signature)``, signature over the
exact claims bytes. Verification checks signature and expiry only; revocation (by jti), case
state, step gating and the kill switch are the gateway's job. One token serves a whole
session, so the jti is not a single-use replay check (RQ-25).
"""

from __future__ import annotations

import base64
import secrets
import sys
import time
from enum import StrEnum
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from pydantic import BaseModel, ConfigDict, Field, ValidationError

DEFAULT_TTL_SECONDS = 30 * 60
MAX_TOKEN_BYTES = 4096


class Mode(StrEnum):
    QA = "qa"  # guest or no eligible disrupted booking: search_policy only
    ACTION = "action"  # PNR login + eligible disrupted booking


class ToolName(StrEnum):
    """The full agent tool inventory (M1 report, Table 5)."""

    SEARCH_POLICY = "search_policy"
    GET_BOOKING = "get_booking"
    GET_CASE_FACTS = "get_case_facts"
    GET_ENTITLEMENTS = "get_entitlements"  # round 2: what the passenger can get now
    SEARCH_FLIGHTS = "search_flights"
    REBOOK_PASSENGER = "rebook_passenger"
    ISSUE_VOUCHER = "issue_voucher"
    SEND_EMAIL = "send_email"
    REQUEST_APPROVAL = "request_approval"
    HANDOFF_TO_HUMAN = "handoff_to_human"


class TokenClaims(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sid: str = Field(min_length=1, max_length=64, description="Session ID")
    jti: str = Field(
        min_length=16,
        max_length=64,
        description="Unique token ID (revocation and audit linkage; not single-use, RQ-25)",
    )
    mode: Mode
    case_id: str | None = Field(default=None, max_length=64)
    pnr: str | None = Field(default=None, pattern=r"^[A-Z0-9]{6}$")
    allowed_tools: frozenset[ToolName]
    iat: int = Field(description="Issued at, Unix seconds")
    exp: int = Field(description="Expiry, Unix seconds")


class TokenError(Exception):
    """Token rejected. The message is safe to log; never show it to the model."""


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    """Strict decoding: any character outside the alphabet, or a non-canonical encoding, is
    an error. One token therefore has exactly one string form (DD-105)."""
    raw = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    if _b64e(raw) != text:
        raise ValueError("non-canonical base64")
    return raw


def issue(
    private_key: Ed25519PrivateKey,
    *,
    sid: str,
    mode: Mode,
    allowed_tools: set[ToolName] | frozenset[ToolName],
    case_id: str | None = None,
    pnr: str | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    now: int | None = None,
) -> str:
    """Issue a signed token. Web app only."""
    if mode is Mode.ACTION and (case_id is None or pnr is None):
        raise ValueError("action-mode tokens need case_id and pnr")
    if mode is Mode.QA and set(allowed_tools) - {ToolName.SEARCH_POLICY}:
        raise ValueError("Q&A-mode tokens may only allow search_policy")
    iat = int(time.time()) if now is None else now
    claims = TokenClaims(
        sid=sid,
        jti=secrets.token_urlsafe(18),
        mode=mode,
        case_id=case_id,
        pnr=pnr,
        allowed_tools=frozenset(allowed_tools),
        iat=iat,
        exp=iat + ttl_seconds,
    )
    body = claims.model_dump_json().encode()
    return f"{_b64e(body)}.{_b64e(private_key.sign(body))}"


def verify(public_key: Ed25519PublicKey, token: str, *, now: int | None = None) -> TokenClaims:
    """Verify signature and expiry, and return the claims. Gateway only."""
    if not isinstance(token, str) or len(token) > MAX_TOKEN_BYTES or token.count(".") != 1:
        raise TokenError("malformed token")
    body_b64, sig_b64 = token.split(".")
    try:
        body, sig = _b64d(body_b64), _b64d(sig_b64)
    except ValueError as exc:
        raise TokenError("malformed token") from exc
    try:
        public_key.verify(sig, body)
    except InvalidSignature as exc:
        raise TokenError("bad signature") from exc
    try:
        claims = TokenClaims.model_validate_json(body)
    except ValidationError as exc:
        raise TokenError("bad claims") from exc
    t = int(time.time()) if now is None else now
    if t >= claims.exp:
        raise TokenError("expired")
    if claims.iat > t + 60:
        raise TokenError("issued in the future")
    return claims


# --- key handling -----------------------------------------------------------------


def generate_keypair() -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    key = Ed25519PrivateKey.generate()
    return key, key.public_key()


def load_private_key(path: str | Path) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise TokenError("not an Ed25519 private key")
    return key


def load_public_key(path: str | Path) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(Path(path).read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise TokenError("not an Ed25519 public key")
    return key


def _keygen(out_dir: str = "secrets") -> None:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    priv, pub = generate_keypair()
    (d / "token_signing.key").write_bytes(
        priv.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    (d / "token_signing.pub").write_bytes(
        pub.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    print(f"wrote {d / 'token_signing.key'} and {d / 'token_signing.pub'} (gitignored)")


if __name__ == "__main__":
    if sys.argv[1:2] == ["keygen"]:
        _keygen(*sys.argv[2:3])
    else:
        print("usage: python -m contracts.token keygen [out_dir]")
