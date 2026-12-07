"""Per-person staff accounts with a second factor (C-18, T-15, T-35). Owner: Mansour.

Every staff member has their own account: staff ID, role (CS staff or supervisor), a
password stored as an scrypt hash, and a TOTP secret (RFC 6238, the codes an authenticator
app shows). There are no shared accounts, so every approval, kill-switch change and read is
logged under one person's ID.

The account file is a secret (``staff_accounts.json`` in the secrets directory, K8): it
holds the hashes and the TOTP secrets. Create entries with::

    python -m staff.accounts add STAFF-01 "Nour Saeed" staff
    python -m staff.accounts add SUP-01 "Hossam Fathy" supervisor

which asks for the password and prints the TOTP secret once, to put into an authenticator
app. Only the standard library is used (``hashlib.scrypt``, ``hmac``), so no new dependency
needed an admission check (C-27).
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import re
import secrets
import struct
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from contracts.runtime import secret_path
from contracts.seed import StaffRole

ACCOUNTS_SECRET = "staff_accounts.json"  # noqa: S105 (a file name); requested in K8 (R-M3); mounted into svc-staff only
STAFF_ID = re.compile(r"^[A-Z]{2,5}-[0-9]{2,4}$")
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}
TOTP_STEP = 30
TOTP_DIGITS = 6


# --- passwords ------------------------------------------------------------------------------


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return "scrypt$" + _b64(salt) + "$" + _b64(digest)


def check_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    got = hashlib.scrypt(password.encode(), salt=_unb64(salt), dklen=32, **_SCRYPT)
    return hmac.compare_digest(got, _unb64(digest))


# --- TOTP (RFC 6238) ------------------------------------------------------------------------


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()  # RFC 6238 default
    offset = mac[-1] & 0x0F
    value = (struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**TOTP_DIGITS
    return f"{value:0{TOTP_DIGITS}d}"


@dataclass
class StaffAccount:
    staff_id: str
    name: str
    role: StaffRole
    password_hash: str = field(repr=False)
    totp_secret: str = field(repr=False)

    @property
    def supervisor(self) -> bool:
        return self.role is StaffRole.SUPERVISOR


class AccountStore:
    """Checks a password and a TOTP code together. A TOTP code is accepted once (no replay
    within its 90-second window), and only the current step and the one either side count."""

    def __init__(self, accounts: list[StaffAccount], clock=time.time) -> None:
        self._accounts = {a.staff_id: a for a in accounts}
        self._last_step: dict[str, int] = {}
        self._lock = threading.Lock()
        self.clock = clock

    @classmethod
    def from_file(cls, path: Path | None = None) -> AccountStore:
        path = path or secret_path(ACCOUNTS_SECRET)
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls([_account(a) for a in raw["accounts"]])

    def get(self, staff_id: str) -> StaffAccount | None:
        return self._accounts.get(staff_id)

    def all(self) -> list[StaffAccount]:
        return sorted(self._accounts.values(), key=lambda a: a.staff_id)

    def authenticate(self, staff_id: str, password: str, code: str) -> StaffAccount | None:
        account = self._accounts.get(staff_id)
        # Always do the slow hash, so the response time doesn't say which staff IDs exist.
        stored = account.password_hash if account else _DUMMY_HASH
        password_ok = check_password(password, stored)
        if account is None or not password_ok or not re.fullmatch(r"\d{6}", code or ""):
            return None
        now_step = int(self.clock()) // TOTP_STEP
        with self._lock:
            for step in (now_step - 1, now_step, now_step + 1):
                if step <= self._last_step.get(staff_id, -1):
                    continue
                if hmac.compare_digest(totp(account.totp_secret, step), code):
                    self._last_step[staff_id] = step
                    return account
        return None


def _account(raw: dict) -> StaffAccount:
    if not STAFF_ID.fullmatch(raw["staff_id"]):
        raise ValueError("invalid staff ID in the account file")
    return StaffAccount(
        staff_id=raw["staff_id"],
        name=raw["name"],
        role=StaffRole(raw["role"]),
        password_hash=raw["password_hash"],
        totp_secret=raw["totp_secret"],
    )


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


# --- provisioning CLI -----------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m staff.accounts")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="add or replace one staff account")
    add.add_argument("staff_id")
    add.add_argument("name")
    add.add_argument("role", choices=[r.value for r in StaffRole])
    add.add_argument("--file", type=Path, default=None)
    args = parser.parse_args(argv)
    if not STAFF_ID.fullmatch(args.staff_id):
        parser.error("staff ID must look like STAFF-01 or SUP-01")
    path = args.file or secret_path(ACCOUNTS_SECRET)
    password = getpass.getpass(f"Password for {args.staff_id} (12+ characters): ")
    if len(password) < 12 or password != getpass.getpass("Again: "):
        print("Passwords must match and be at least 12 characters.", file=sys.stderr)
        return 1
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"accounts": []}
    data["accounts"] = [a for a in data["accounts"] if a["staff_id"] != args.staff_id]
    secret = new_totp_secret()
    data["accounts"].append(
        {
            "staff_id": args.staff_id,
            "name": args.name,
            "role": args.role,
            "password_hash": hash_password(password),
            "totp_secret": secret,
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    path.chmod(0o600)
    print(
        f"Added {args.staff_id}. Put this secret into an authenticator app now; it is not "
        "shown again:"
    )
    print(f"  {secret}")
    print(f"  otpauth://totp/NileAir:{args.staff_id}?secret={secret}&issuer=NileAir")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
