"""svc-retrieval entrypoint (R-01): ``uvicorn retrieval.main:app``. Owner: Ganna.

Everything comes from K8 (``contracts.runtime``) and the container's settings:

- the caller key the gateway presents (secret ``retrieval_caller_key``): no key, no start;
- the embedding model, through Rinal's checksum loader only (C-20, RG-22): the pinned
  revision, every file's SHA-256, safetensors only, from ``NILEAIR_MODEL_CACHE_DIR``. Without
  the model library, or if a check fails, the service does not start. It never falls back to
  the test embedder, which would answer, but badly;
- the policy corpus (``NILEAIR_POLICY_DIR``, default ``/app/policy``), the reviewed files
  from ``main`` (C-19): no policy files, no start.

The indexes are in Postgres (8 Dec 2026): D4, written by CI's policy ingest only (C-19), and
D9, written by intake's partner uploads only, both read here as svc_retrieval. With an empty
D4 the service does not start. ``file_indexes`` builds the policy index in this process from
the files instead, for tests and the one-process demo.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI

from contracts.runtime import read_secret
from retrieval.client import CALLER_KEY_SECRET
from retrieval.embedder import Embedder, from_env
from retrieval.index import InMemoryVectorIndex, VectorIndex
from retrieval.ingest import build_policy_index, load_policy_docs
from retrieval.search import SearchService
from retrieval.service import create_retrieval_app

POLICY_DIR_ENV = "NILEAIR_POLICY_DIR"

logger = logging.getLogger("retrieval")


def load_embedder() -> Embedder:
    try:
        return from_env()  # the checked model; the end-to-end run's local one on request
    except ImportError:
        raise RuntimeError(
            "the embedding model library is not installed (the 'embeddings' extra); "
            "retrieval does not start without its checked model (C-20)"
        ) from None


def postgres_indexes(embedder: Embedder) -> tuple[VectorIndex, VectorIndex]:
    """D4 (written by CI only) and D9 (written by intake only), read as svc_retrieval."""
    import dbkit
    from contracts.runtime import Service
    from retrieval.pg_index import PostgresVectorIndex

    def connect():
        return dbkit.connect(Service.RETRIEVAL)

    return (PostgresVectorIndex(connect, "d4_policy.chunks"),
            PostgresVectorIndex(connect, "d9_partner.chunks"))  # fmt: skip


def file_indexes(embedder: Embedder) -> tuple[VectorIndex, VectorIndex]:
    """The policy index built in this process from the reviewed files, and no partner
    chunks: for tests and the one-process demo."""
    policy_dir = Path(os.environ.get(POLICY_DIR_ENV, "/app/policy"))
    if not policy_dir.is_dir() or not load_policy_docs(policy_dir):
        raise RuntimeError(f"no policy files in {policy_dir} (set {POLICY_DIR_ENV})")
    return build_policy_index(policy_dir, embedder), InMemoryVectorIndex()


def build(
    *,
    embedder: Embedder | None = None,
    indexes: Callable[[Embedder], tuple[VectorIndex, VectorIndex]] = postgres_indexes,
) -> FastAPI:
    caller_key = read_secret(CALLER_KEY_SECRET)
    embedder = embedder if embedder is not None else load_embedder()
    policy, partner = indexes(embedder)
    if not policy.owners():  # never answer without policy: CI's ingest writes D4 first
        raise RuntimeError("the policy index (D4) is empty: run the policy ingest first")
    search = SearchService(embedder=embedder, policy=policy, partner=partner)
    logger.info("retrieval.start")
    app = create_retrieval_app(search=search, caller_key=caller_key)
    app.state.search = search
    return app


_app: FastAPI | None = None


def __getattr__(name: str) -> FastAPI:  # build only when uvicorn asks for ``app``, not on import
    global _app
    if name == "app":
        if _app is None:  # uvicorn looks ``app`` up more than once: build one service only
            _app = build()
        return _app
    raise AttributeError(name)
