"""Accounts for the local end-to-end run (infra/compose.e2e.yaml). NOT FOR PRODUCTION.

Run from the repository root with the project's Python, after make-secrets.sh:

    python infra/e2e/setup.py

It writes, into ./secrets (gitignored, never committed):
- staff_accounts.json: a supervisor SUP-01 and a CS agent STAFF-01, each with a random
  password and TOTP secret, made with Mansour's own hashing (staff.accounts);
- partner_keys.json: a key for partner P-HTL-01, stored as a hash (intake.partners);
- e2e_credentials.json: the passwords, TOTP secrets and partner key, for infra/e2e/check.py.
Existing files are kept, so a second run changes nothing.
"""

from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "services"), str(ROOT / "packages"), str(ROOT)]

from intake.partners import PartnerKeyStore  # noqa: E402
from staff.accounts import hash_password, new_totp_secret  # noqa: E402

SECRETS = ROOT / "secrets"
CREDENTIALS = SECRETS / "e2e_credentials.json"
PEOPLE = [("SUP-01", "Test Supervisor", "supervisor"), ("STAFF-01", "Test Agent", "staff")]


def main() -> int:
    if CREDENTIALS.exists():
        print(f"kept     {CREDENTIALS}")
        return 0
    accounts, creds = [], {"staff": {}}
    for staff_id, name, role in PEOPLE:
        password, totp_secret = secrets.token_urlsafe(18), new_totp_secret()
        accounts.append({"staff_id": staff_id, "name": name, "role": role,
                         "password_hash": hash_password(password),
                         "totp_secret": totp_secret})  # fmt: skip
        creds["staff"][staff_id] = {"password": password, "totp_secret": totp_secret}
    (SECRETS / "staff_accounts.json").write_text(json.dumps({"accounts": accounts}, indent=2),
                                                 encoding="utf-8")  # fmt: skip
    creds["partner_key"] = PartnerKeyStore(SECRETS / "partner_keys.json").issue("P-HTL-01")
    CREDENTIALS.write_text(json.dumps(creds, indent=2), encoding="utf-8")
    print(f"wrote    {SECRETS / 'staff_accounts.json'}, partner_keys.json and {CREDENTIALS.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
