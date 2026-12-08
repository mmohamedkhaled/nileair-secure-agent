"""svc-retrieval entrypoint (R-01): ``uvicorn retrieval.main:app``. Owner: Ganna.

Everything comes from K8 (``contracts.runtime``) and the container's settings:

- the caller key the gateway presents (secret ``retrieval_caller_key``): no key, no start;
- the embedding model, through Rinal's checksum loader only (C-20, RG-22): the pinned
  revision, every file's SHA-256, safetensors only, from ``NILEAIR_MODEL_CACHE_DIR``. Without
  the model library, or if a check fails, the service does not start. It never falls back to
  the test embedder, which would answer, but badly;
- the policy corpus (``NILEAIR_POLICY_DIR``, default ``/app/policy``), the reviewed files
  from ``main`` (C-19): no policy files, no start.

Status, stated plainly: the policy index is built in memory from those files at start-up,
and the partner index is empty, because partner chunks live in svc-intake's memory. Both move
to Postgres (D4 written by CI only, D9 written by intake) with the database versions.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import FastAPI

from contracts.runtime import Env, read_secret
from retrieval.client import CALLER_KEY_SECRET
from retrieval.embedder import BgeEmbedder, Embedder
from retrieval.index import InMemoryVectorIndex
from retrieval.ingest import build_policy_index, load_policy_docs
from retrieval.search import SearchService
from retrieval.service import create_retrieval_app

POLICY_DIR_ENV = "NILEAIR_POLICY_DIR"

logger = logging.getLogger("retrieval")


def load_embedder() -> Embedder:
    try:
        return BgeEmbedder.from_checked_model(os.environ.get(Env.MODEL_CACHE_DIR) or None)
    except ImportError:
        raise RuntimeError(
            "the embedding model library is not installed (the 'embeddings' extra); "
            "retrieval does not start without its checked model (C-20)"
        ) from None


def build(*, embedder: Embedder | None = None) -> FastAPI:
    caller_key = read_secret(CALLER_KEY_SECRET)
    policy_dir = Path(os.environ.get(POLICY_DIR_ENV, "/app/policy"))
    docs = load_policy_docs(policy_dir) if policy_dir.is_dir() else []
    if not docs:
        raise RuntimeError(f"no policy files in {policy_dir} (set {POLICY_DIR_ENV})")
    embedder = embedder if embedder is not None else load_embedder()
    policy = build_policy_index(policy_dir, embedder)
    search = SearchService(embedder=embedder, policy=policy, partner=InMemoryVectorIndex())
    logger.info("retrieval.start policy_docs=%d", len(docs))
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
