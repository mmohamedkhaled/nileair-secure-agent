"""svc-intake entrypoint (R-01): ``uvicorn intake.main:app``. Owner: Ganna.

Everything comes from K8 (``contracts.runtime``) and the container's settings:

- the caller key the web app presents (secret ``intake_caller_key``): no key, no start;
- the parser sandbox's two folders (``NILEAIR_SANDBOX_INBOX``, ``NILEAIR_SANDBOX_OUTBOX``),
  cleared of leftover job files at start-up, since no one is waiting for them any more;
- the extractor (Khaled's ``AnthropicClient``; the entrypoint turns the key file into
  ``ANTHROPIC_API_KEY`` and Compose sets ``NILEAIR_EXTRACTOR_MODEL``);
- the alert feed file (``NILEAIR_INTAKE_EVENTS``, default ``/events/intake.jsonl``);
- the K7 seed file (``NILEAIR_SEED_FILE``) for the partners' IDs: no seed file, no start;
- partner key hashes (secret ``partner_keys.json``, written offline by
  ``python -m intake.partners issue-key``);
- the embedding model, through Rinal's checksum loader (C-20). Without it, partner uploads
  answer 503 and receipts still work.

Status, stated plainly: the stores (uploads D1, facts D2, partner index D9) are in this
process's memory until their Postgres versions exist. Receipts and partner uploads work, but
another container cannot yet read these facts or chunks.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI

from contracts.runtime import Env, read_secret, secret_path
from contracts.seed import SeedFixtures
from intake.client import CALLER_KEY_SECRET
from intake.events import EventLog
from intake.facts_store import InMemoryCaseFactsStore
from intake.partners import PartnerKeyStore, PartnerUploads
from intake.pipeline import ReceiptPipeline
from intake.rates import ReceiptPolicy
from intake.runner import SandboxRunner
from intake.service import create_intake_app
from intake.store import RawStore, UploadStore
from llm_client.interface import LLMClient
from retrieval.embedder import Embedder
from retrieval.index import InMemoryVectorIndex

PARTNER_KEYS_SECRET = "partner_keys.json"  # noqa: S105 - a file name, not a secret
SEED_FILE_ENV = "NILEAIR_SEED_FILE"
EVENTS_ENV = "NILEAIR_INTAKE_EVENTS"

logger = logging.getLogger("intake")


def sweep(folder: Path) -> int:
    """Delete every file in a sandbox folder; return how many. A missing folder is empty."""
    removed = 0
    for path in folder.glob("*") if folder.is_dir() else []:
        if not path.is_file():
            continue
        try:
            path.unlink(missing_ok=True)
            removed += 1
        except OSError:  # harmless to leave (job IDs are random); a crash loop is not
            logger.warning("intake.sweep_skipped folder=%s", folder.name)
    return removed


def load_partner_embedder() -> Embedder | None:
    """The real model through the checksum loader, or None if it cannot be loaded here."""
    from retrieval.embedder import BgeEmbedder
    from supplychain.models import ModelIntegrityError

    try:
        return BgeEmbedder.from_checked_model(os.environ.get(Env.MODEL_CACHE_DIR) or None)
    except ImportError:
        logger.warning("intake.partner_uploads_off cause=no_model_library")
    except (OSError, ModelIntegrityError):
        logger.error("intake.partner_uploads_off cause=model_check_failed")
    return None


def _partner_ids(seed: Path) -> set[str]:
    if not seed.is_file():
        raise RuntimeError(f"seed file not found: {seed} (set {SEED_FILE_ENV})")
    fixtures = SeedFixtures.model_validate_json(seed.read_text(encoding="utf-8"))
    return {p.partner_id for p in fixtures.partners}


def build(
    *,
    llm: LLMClient | None = None,
    embedder_loader: Callable[[], Embedder | None] = load_partner_embedder,
) -> FastAPI:
    caller_key = read_secret(CALLER_KEY_SECRET)
    partner_ids = _partner_ids(Path(os.environ.get(SEED_FILE_ENV, "seed/fixtures_v0.json")))
    inbox = Path(os.environ.get(Env.SANDBOX_INBOX, "/inbox"))
    outbox = Path(os.environ.get(Env.SANDBOX_OUTBOX, "/outbox"))
    swept = sweep(inbox) + sweep(outbox)
    logger.info("intake.start swept=%d", swept)
    runner = SandboxRunner(inbox, outbox)
    events = EventLog(Path(os.environ.get(EVENTS_ENV, "/events/intake.jsonl")))
    if llm is None:
        from llm_client.anthropic_client import AnthropicClient

        llm = AnthropicClient()
    pipeline = ReceiptPipeline(
        runner=runner,
        llm=llm,
        facts=InMemoryCaseFactsStore(),
        uploads=UploadStore(),
        raw=RawStore(),
        policy=ReceiptPolicy.load(),
        events=events,
    )
    embedder = embedder_loader()
    partner_uploads = keys = None
    if embedder is not None:
        keys = PartnerKeyStore(secret_path(PARTNER_KEYS_SECRET))
        partner_uploads = PartnerUploads(
            runner=runner,
            embedder=embedder,
            index=InMemoryVectorIndex(),
            partner_ids=partner_ids,
            events=events,
        )
    app = create_intake_app(
        pipeline=pipeline, caller_key=caller_key, partner_uploads=partner_uploads, partner_keys=keys
    )
    app.state.pipeline, app.state.partner_uploads = pipeline, partner_uploads
    return app


_app: FastAPI | None = None


def __getattr__(name: str) -> FastAPI:  # build only when uvicorn asks for ``app``, not on import
    global _app
    if name == "app":
        if _app is None:  # uvicorn looks ``app`` up more than once: build one service only
            _app = build()
        return _app
    raise AttributeError(name)
