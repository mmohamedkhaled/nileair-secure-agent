"""Embedders. Production: BAAI/bge-small-en-v1.5, pinned and checksum-verified (C-20, T-20, T-25).
Tests and CI: a deterministic hashing embedder, so nothing downloads a model.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections.abc import Callable
from typing import Protocol

DIM = 384


class Embedder(Protocol):
    dim: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


def cosine(a: list[float], b: list[float]) -> float:
    """Dot product of two unit vectors; 0.0 if either is all zero."""
    return sum(x * y for x, y in zip(a, b, strict=True))


class HashingEmbedder:
    """Bag of words and word pairs hashed into ``dim`` buckets, then L2-normalised."""

    def __init__(self, dim: int = DIM) -> None:
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        words = re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", text).lower())
        tokens = words + [f"{a} {b}" for a, b in zip(words, words[1:], strict=False)]
        vector = [0.0] * self.dim
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
            sign = 1.0 if int(digest[8], 16) % 2 == 0 else -1.0
            vector[int(digest[:8], 16) % self.dim] += sign
        norm = math.sqrt(sum(x * x for x in vector))
        return [x / norm for x in vector] if norm else vector

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class BgeEmbedder:
    """The real model, through Rinal's checksum loader (RG-22). Needs the ``embeddings`` extra.

    ``load_model(repo_id, revision, sha256)`` returns a local path to a pinned revision whose
    safetensors weights matched the SHA-256; it never loads a pickle file.
    """

    REPO_ID = "BAAI/bge-small-en-v1.5"
    QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

    def __init__(self, load_model: Callable[[str, str, str], str], revision: str, sha256: str):
        from sentence_transformers import SentenceTransformer  # optional extra

        self.dim = DIM
        self._model = SentenceTransformer(load_model(self.REPO_ID, revision, sha256), device="cpu")

    @classmethod
    def from_checked_model(cls, cache_dir: str | None = None) -> BgeEmbedder:
        """The pinned model (``supplychain.models.EMBEDDER``), verified by Rinal's checksum
        loader before it is loaded (C-20, RG-22). Raises ImportError without the
        ``embeddings`` extra, before anything is downloaded, and ``ModelIntegrityError`` if a
        check fails."""
        from supplychain.models import EMBEDDER, load_model

        def load(repo_id: str, revision: str, sha256: str) -> str:
            return str(load_model(repo_id, revision, sha256, cache_dir=cache_dir))

        return cls(load, EMBEDDER.revision, EMBEDDER.sha256)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(texts, normalize_embeddings=True)
        return [[float(x) for x in v] for v in vectors]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([self.QUERY_PREFIX + text])[0]


EMBEDDER_ENV = "NILEAIR_EMBEDDER"


def from_env() -> Embedder:
    """The embedder a service or the CI ingest uses: the checked bge model unless
    ``NILEAIR_EMBEDDER`` names another. The test embedder is never one of the choices (C-20).
    The policy index and the service that searches it must use the same choice."""
    import os

    from contracts.runtime import Env

    choice = os.environ.get(EMBEDDER_ENV, "bge")
    if choice == "bge":
        return BgeEmbedder.from_checked_model(os.environ.get(Env.MODEL_CACHE_DIR) or None)
    if choice == "ollama":  # the end-to-end test run only (infra/compose.e2e.yaml)
        return OllamaEmbedder(
            os.environ.get("NILEAIR_OLLAMA_URL", "http://host.docker.internal:11434"),
            os.environ.get("NILEAIR_EMBEDDER_MODEL", "nomic-embed-text"),
        )
    raise RuntimeError(f"unknown {EMBEDDER_ENV}: {choice!r}")


class OllamaEmbedder:
    """A local Ollama embedding model, for the end-to-end test run only (8 Dec 2026).

    Never the production default: Ollama's models are not checked by Rinal's loader (C-20),
    so ``from_env`` picks it only when the test-only Compose override asks for it. The policy
    index and the searches must use the same model, so the override sets it for the CI
    ingest job, retrieval and intake alike. nomic-embed-text wants a task prefix.
    """

    def __init__(self, base_url: str, model: str, *, timeout_s: float = 120.0,
                 send=None) -> None:  # fmt: skip
        import json
        import urllib.request
        from urllib.parse import urlsplit

        if urlsplit(base_url).scheme not in ("http", "https"):
            raise ValueError("Ollama URL must be http or https")
        self.url, self.model, self.dim = base_url.rstrip("/") + "/api/embed", model, 0

        def post(url: str, payload: dict, timeout: float) -> dict:
            req = urllib.request.Request(  # noqa: S310 - http(s) only, checked above
                url, data=json.dumps(payload).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})  # fmt: skip
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - checked
                return json.loads(resp.read())

        self._send, self._timeout = send or post, timeout_s

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        reply = self._send(self.url, {"model": self.model, "input": texts}, self._timeout)
        vectors = [[float(x) for x in v] for v in reply["embeddings"]]
        self.dim = len(vectors[0])
        return vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([f"search_document: {t}" for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([f"search_query: {text}"])[0]
