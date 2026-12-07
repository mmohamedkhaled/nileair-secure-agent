"""svc-opsfeed entrypoint (R-01): ``python -m opsfeed.main``. Owner: Mansour.

Sends one scripted scenario of signed flight-ops events to svc-booking and exits::

    python -m opsfeed.main --scenario layla
    python -m opsfeed.main --scenario storm   # 8 cancellations: 5 applied, 3 held for staff

The private key is the K8 secret ``opsfeed_signing.key`` (PEM, Ed25519), mounted into
svc-opsfeed only; svc-booking holds the public half (request R-M1). Create a pair with
``python -m opsfeed.main keygen`` (writes into the secrets directory, never overwrites).
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from contracts.runtime import read_secret, secret_path
from opsfeed.simulator import scenario

KEY_SECRET = "opsfeed_signing.key"  # noqa: S105 (file names)
PUB_SECRET = "opsfeed_signing.pub"  # noqa: S105


def keygen() -> int:
    key_path, pub_path = secret_path(KEY_SECRET), secret_path(PUB_SECRET)
    if key_path.exists() or pub_path.exists():
        print("ops feed keys already exist; not overwriting", file=sys.stderr)
        return 1
    key = Ed25519PrivateKey.generate()
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    key_path.chmod(0o600)
    pub_path.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    print(f"wrote {key_path.name} and {pub_path.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m opsfeed.main")
    parser.add_argument("command", nargs="?", default="send", choices=["send", "keygen"])
    parser.add_argument("--scenario", default="layla", choices=["layla", "storm"])
    parser.add_argument("--url", default="http://svc-booking:8000/v1/ops-events")
    args = parser.parse_args(argv)
    if args.command == "keygen":
        return keygen()
    if not args.url.startswith(("http://svc-booking", "http://127.0.0.1")):
        parser.error("events go only to svc-booking on the internal network")
    key = serialization.load_pem_private_key(read_secret(KEY_SECRET).encode(), password=None)
    assert isinstance(key, Ed25519PrivateKey)  # noqa: S101
    for signed in scenario(args.scenario, key):
        req = urllib.request.Request(  # noqa: S310 (internal http URL, checked above)
            args.url,
            data=signed.model_dump_json().encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
                outcome = json.loads(resp.read())["outcome"]
        except urllib.error.HTTPError as err:
            outcome = json.loads(err.read() or b"{}").get("outcome", f"http {err.code}")
        print(f"{signed.event.flight_id} {signed.event.status.value}: {outcome}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
