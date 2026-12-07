"""Model checksum loader (C-20; T-20 swapped weights, T-25 pickle model file). Owner: Rinal.

    from supplychain.models import EMBEDDER, load_model
    path = load_model(EMBEDDER.repo_id, EMBEDDER.revision, EMBEDDER.sha256)
    SentenceTransformer(str(path), local_files_only=True)   # retrieval (Ganna, RG-22)

What ``load_model`` guarantees about the directory it returns:

- It was fetched at a full 40-character commit, never a branch or tag that can move.
- It holds only allow-listed file types: JSON, text and ``.safetensors``. Pickle formats
  (``.bin``, ``.pt``, ``.pkl``, ``.ckpt`` ...) are never downloaded, and if one is present
  anyway, the load fails. The repo really does ship ``pytorch_model.bin`` beside the
  safetensors file, which is exactly the T-25 path.
- The weights file matches the SHA-256 the caller pinned and has a valid safetensors
  header (so a pickle renamed to ``.safetensors`` is refused too).
- For a model in ``PINS``, every other file matches its pinned SHA-256 as well, so a
  swapped tokenizer or config is caught, not only swapped weights.

A failed check deletes the download and raises ``ModelIntegrityError``; nothing is returned,
so nothing unchecked can be loaded. A verified copy is reused offline on later calls.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from contracts.runtime import Env

WEIGHTS_FILE = "model.safetensors"
ALLOWED_SUFFIXES = frozenset({".json", ".txt", ".safetensors"})
ALLOW_PATTERNS = ("*.json", "*.txt", "*.safetensors")  # what we ask the hub for
PICKLE_SUFFIXES = frozenset(
    {".bin", ".pt", ".pth", ".pkl", ".pickle", ".ckpt", ".joblib", ".npy", ".npz", ".h5"}
)
MAX_SAFETENSORS_HEADER = 100 * 1024 * 1024

_REVISION = re.compile(r"^[0-9a-f]{40}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_REPO_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")


class ModelIntegrityError(Exception):
    """The model could not be proven to be the pinned one. Never load it."""


@dataclass(frozen=True)
class ModelPin:
    repo_id: str
    revision: str  # full commit hash on the Hugging Face Hub
    sha256: str  # of WEIGHTS_FILE
    license: str
    files: Mapping[str, str] = field(default_factory=dict)  # other files: path -> SHA-256


# Recorded 7 Dec 2026 from the Hub API (commit, and the LFS SHA-256 of the weights) and by
# hashing each small file downloaded at that commit. Change only in a reviewed PR, together
# with the AI-BOM, after a ModelScan run on the new revision.
EMBEDDER = ModelPin(
    repo_id="BAAI/bge-small-en-v1.5",
    revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
    sha256="3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad",
    license="MIT",
    files={
        "1_Pooling/config.json": "d1caf60c96f5fba2157c0c26b76d80818fad6cf0b8eb5e73ec372ff9818eba5c",
        "config.json": "094f8e891b932f2000c92cfc663bac4c62069f5d8af5b5278c4306aef3084750",
        "config_sentence_transformers.json": (
            "940d5f50db195fa6e5e6a4f122c095f77880de259d74b14a65779ed48bdd7c56"
        ),
        "modules.json": "84e40c8e006c9b1d6c122e02cba9b02458120b5fb0c87b746c41e0207cf642cf",
        "sentence_bert_config.json": (
            "84e39fda68ccbff05bfa723ae9c0e70e23e2ec373b76e0f8c6e71af72a693cbf"
        ),
        "special_tokens_map.json": (
            "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3"
        ),
        "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
        "tokenizer_config.json": "9261e7d79b44c8195c1cada2b453e55b00aeb81e907a6664974b4d7776172ab3",
        "vocab.txt": "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
    },
)

PINS: dict[tuple[str, str], ModelPin] = {(EMBEDDER.repo_id, EMBEDDER.revision): EMBEDDER}

# fetch(repo_id, revision, allow_patterns, into_dir) downloads a snapshot into into_dir.
Fetcher = Callable[[str, str, tuple[str, ...], Path], None]


def load_model(
    repo_id: str,
    revision: str,
    sha256: str,
    *,
    cache_dir: str | Path | None = None,
    fetch: Fetcher | None = None,
) -> Path:
    """Return a local directory holding the verified model, downloading it if needed."""
    if not _REPO_ID.match(repo_id):
        raise ModelIntegrityError("repo_id must look like 'owner/name'")
    if not _REVISION.match(revision):
        raise ModelIntegrityError("revision must be a full 40-character commit hash")
    if not _SHA256.match(sha256):
        raise ModelIntegrityError("sha256 must be 64 lowercase hex characters")
    pin = PINS.get((repo_id, revision))
    if pin is not None and pin.sha256 != sha256:
        raise ModelIntegrityError("sha256 differs from the pinned value for this revision")
    files = pin.files if pin else {}

    root = Path(cache_dir or os.environ.get(Env.MODEL_CACHE_DIR, "") or "models")
    dest = root / repo_id.replace("/", "--") / revision
    if dest.is_dir():
        verify_model_dir(dest, sha256, files)  # a cached copy is re-checked every time
        return dest

    root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".download-", dir=root))
    try:
        (fetch or _hub_fetch)(repo_id, revision, ALLOW_PATTERNS, tmp)
        shutil.rmtree(tmp / ".cache", ignore_errors=True)  # the hub client's bookkeeping
        verify_model_dir(tmp, sha256, files)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp.rename(dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return dest


def verify_model_dir(path: Path, sha256: str, files: Mapping[str, str] | None = None) -> None:
    """Raise ``ModelIntegrityError`` unless ``path`` holds exactly a safe, pinned model."""
    path = Path(path)
    found: dict[str, Path] = {}
    for p in sorted(path.rglob("*")):
        rel = p.relative_to(path).as_posix()
        if p.is_symlink():
            raise ModelIntegrityError(f"symlink in model directory: {rel}")
        if not p.is_file():
            continue
        suffix = p.suffix.lower()
        if suffix in PICKLE_SUFFIXES:
            raise ModelIntegrityError(f"pickle-format file refused: {rel}")
        if suffix not in ALLOWED_SUFFIXES:
            raise ModelIntegrityError(f"file type not allowed: {rel}")
        found[rel] = p

    weights = found.get(WEIGHTS_FILE)
    if weights is None:
        raise ModelIntegrityError(f"{WEIGHTS_FILE} missing")
    if _sha256_file(weights) != sha256:
        raise ModelIntegrityError(f"{WEIGHTS_FILE} does not match the pinned SHA-256")
    _check_safetensors_header(weights)

    if files:
        for rel, expected in files.items():
            if rel not in found:
                raise ModelIntegrityError(f"pinned file missing: {rel}")
            if _sha256_file(found[rel]) != expected:
                raise ModelIntegrityError(f"{rel} does not match its pinned SHA-256")
        extra = set(found) - set(files) - {WEIGHTS_FILE}
        if extra:
            raise ModelIntegrityError(f"unpinned files present: {sorted(extra)}")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _check_safetensors_header(path: Path) -> None:
    """A safetensors file starts with a little-endian u64 length and a JSON header."""
    with path.open("rb") as f:
        raw = f.read(8)
        if len(raw) != 8:
            raise ModelIntegrityError("weights file too short to be safetensors")
        (n,) = struct.unpack("<Q", raw)
        if n == 0 or n > MAX_SAFETENSORS_HEADER:
            raise ModelIntegrityError("weights file is not safetensors (bad header length)")
        try:
            header = json.loads(f.read(n))
        except (UnicodeDecodeError, ValueError):
            raise ModelIntegrityError("weights file is not safetensors (bad header)") from None
    if not isinstance(header, dict) or not any(
        isinstance(v, dict) and "dtype" in v for v in header.values()
    ):
        raise ModelIntegrityError("weights file is not safetensors (no tensors)")


def _hub_fetch(repo_id: str, revision: str, patterns: tuple[str, ...], into: Path) -> None:
    try:
        from huggingface_hub import snapshot_download
    except ImportError:  # optional: installed with the 'embeddings' extra
        raise ModelIntegrityError(
            "huggingface_hub is not installed; install the embeddings extra"
        ) from None
    snapshot_download(
        repo_id=repo_id, revision=revision, allow_patterns=list(patterns), local_dir=str(into)
    )


def main(argv: list[str] | None = None) -> int:
    """``python -m supplychain.models [--cache-dir DIR]``: fetch and verify every pin."""
    import argparse

    parser = argparse.ArgumentParser(description="Download and verify the pinned models.")
    parser.add_argument("--cache-dir", default=None)
    args = parser.parse_args(argv)
    for pin in PINS.values():
        path = load_model(pin.repo_id, pin.revision, pin.sha256, cache_dir=args.cache_dir)
        print(f"verified {pin.repo_id}@{pin.revision[:12]} -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
