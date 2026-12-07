"""Test helpers for the model loader: a tiny valid safetensors file and a fake hub."""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path


def safetensors_bytes() -> bytes:
    header = json.dumps({"w": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}).encode()
    return struct.pack("<Q", len(header)) + header + b"\x00\x00\x80\x3f"


WEIGHTS = safetensors_bytes()
WEIGHTS_SHA = hashlib.sha256(WEIGHTS).hexdigest()


def fake_fetch(extra: dict[str, bytes] | None = None, weights: bytes = WEIGHTS):
    """A fetcher that writes a snapshot instead of downloading one; records its calls."""
    calls: list[tuple] = []

    def fetch(repo_id: str, revision: str, patterns: tuple[str, ...], into: Path) -> None:
        calls.append((repo_id, revision, patterns))
        (into / "model.safetensors").write_bytes(weights)
        (into / "config.json").write_text("{}")
        for name, data in (extra or {}).items():
            (into / name).parent.mkdir(parents=True, exist_ok=True)
            (into / name).write_bytes(data)

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch
