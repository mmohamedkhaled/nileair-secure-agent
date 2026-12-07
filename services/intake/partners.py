"""Partner uploads (C-26, C-7, T-4, T-22). Owner: Ganna.

- One account per partner, proven by a long random key. Only the key's SHA-256 is stored;
  issuing a new key revokes the old one. Keys are issued at run time, never from the seed.
- PDF (through the parser sandbox, visible text only) or CSV, under size, page and row caps.
- Chunks are deduplicated within the upload and capped at 20; an upload **replaces all of that
  partner's chunks** and never touches another partner's. A refused upload changes nothing.

    python -m intake.partners issue-key P-HTL-01 [--store .data/partner_key_hashes.json]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import logging
import re
import secrets
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from contracts.retrieval import ChunkSource
from intake.events import EventLog
from intake.filetypes import sniff
from intake.limits import (
    PARTNER_MAX_BYTES,
    PARTNER_MAX_CHUNKS,
    PARTNER_MAX_CSV_ROWS,
    PARTNER_MAX_PAGES,
    PARTNER_MAX_RAW_CHUNKS,
)
from intake.models import Reason, UploadKind
from intake.runner import ParserRunner
from retrieval.chunker import Doc, chunk_plain
from retrieval.embedder import Embedder, cosine
from retrieval.index import VectorIndex

logger = logging.getLogger("intake")
DEFAULT_KEY_STORE = Path(".data/partner_key_hashes.json")  # .data/ is gitignored
NEAR_DUPLICATE = 0.95
MAX_CELL_CHARS = 500
_PARTNER_ID = re.compile(r"^[A-Z0-9-]{1,40}$")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class PartnerKeyStore:
    """partner_id -> SHA-256 of its current key. Optionally persisted as JSON at ``path``."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._hashes: dict[str, str] = {}
        if path is not None and path.exists():
            self._hashes = dict(json.loads(path.read_text(encoding="utf-8")))

    def issue(self, partner_id: str) -> str:
        key = secrets.token_urlsafe(32)
        self._hashes[partner_id] = _hash(key)  # replaces, and so revokes, any earlier key
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._hashes, indent=2), encoding="utf-8")
        return key

    def partner_for(self, key: str) -> str | None:
        if not key:
            return None
        digest = _hash(key)
        return next((pid for pid, h in self._hashes.items() if secrets.compare_digest(h, digest)),
                    None)  # fmt: skip


@dataclass(frozen=True)
class PartnerUploadOutcome:
    accepted: bool
    reason: Reason | None
    chunks: int


def _refused(reason: Reason) -> PartnerUploadOutcome:
    return PartnerUploadOutcome(False, reason, 0)


def _csv_text(content: bytes) -> str | Reason:
    try:
        text = content.decode("utf-8")
        rows = list(csv.reader(io.StringIO(text)))
    except (UnicodeDecodeError, csv.Error):
        return Reason.UNREADABLE
    if len(rows) - 1 > PARTNER_MAX_CSV_ROWS:
        return Reason.TOO_LARGE
    if len(rows) < 2:
        return Reason.UNREADABLE
    header = [h.strip()[:MAX_CELL_CHARS] for h in rows[0]]
    lines = []
    for row in rows[1:]:
        cells = [c.strip()[:MAX_CELL_CHARS] for c in row]
        lines.append(
            "; ".join(f"{h}: {c}" if h else c for h, c in zip(header, cells, strict=False))
        )
    return "\n".join(line for line in lines if line.strip())


def _normalised(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).lower().split())


class PartnerUploads:
    def __init__(self, *, runner: ParserRunner, embedder: Embedder, index: VectorIndex,
                 partner_ids: set[str], events: EventLog | None = None) -> None:  # fmt: skip
        self.runner, self.embedder, self.index = runner, embedder, index
        self.partner_ids = set(partner_ids)
        self.events = events  # hidden-text flags for the alert service (R-05b); None in tests

    def upload(
        self, partner_id: str, content: bytes, declared_kind: UploadKind
    ) -> PartnerUploadOutcome:  # noqa: E501
        if partner_id not in self.partner_ids:
            raise ValueError("unknown partner")  # the endpoint authenticates before calling
        if len(content) > PARTNER_MAX_BYTES:
            return _refused(Reason.TOO_LARGE)
        sha = hashlib.sha256(content).hexdigest()
        if declared_kind is UploadKind.PDF:
            if sniff(content) is not UploadKind.PDF:
                return _refused(Reason.WRONG_TYPE)
            parsed = self.runner.parse(content, UploadKind.PDF, PARTNER_MAX_PAGES)
            if not parsed.ok:
                return _refused(parsed.error or Reason.UNPARSEABLE)
            if any(p.hidden_alnum_chars for p in parsed.pages):
                logger.warning("intake.partner_hidden_text partner=%s sha=%s", partner_id, sha)
                if self.events is not None:  # the text is never indexed; supervisors hear of it
                    self.events.hidden_text(sha, partner_id=partner_id)
            text = "\n\n".join(p.visible_text for p in parsed.pages)  # never the hidden text
        elif declared_kind is UploadKind.CSV:
            csv_text = _csv_text(content)
            if isinstance(csv_text, Reason):
                return _refused(csv_text)
            text = csv_text
        else:
            return _refused(Reason.WRONG_TYPE)
        if not text.strip():
            return _refused(Reason.UNREADABLE)

        doc = Doc(f"partner/{partner_id}/{sha[:12]}", sha[:12], text)
        chunks = chunk_plain(doc, ChunkSource.PARTNER)
        if len(chunks) > PARTNER_MAX_RAW_CHUNKS:  # refuse a flood before paying to embed it
            logger.info("intake.partner_rejected partner=%s reason=too_many_chunks", partner_id)
            return _refused(Reason.TOO_MANY_CHUNKS)
        vectors = self.embedder.embed_documents([c.text for c in chunks])
        items: list = []
        seen: set[str] = set()
        for chunk, vec in zip(chunks, vectors, strict=True):
            key = _normalised(chunk.text)
            if key in seen or any(cosine(vec, v) >= NEAR_DUPLICATE for _, v in items):
                continue
            seen.add(key)
            items.append((chunk, vec))
        if len(items) > PARTNER_MAX_CHUNKS:
            logger.info("intake.partner_rejected partner=%s reason=too_many_chunks", partner_id)
            return _refused(Reason.TOO_MANY_CHUNKS)
        self.index.replace_owner(partner_id, items)
        logger.info(
            "intake.partner_upload partner=%s sha=%s chunks=%d", partner_id, sha, len(items)
        )
        return PartnerUploadOutcome(True, None, len(items))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Partner account keys.")
    sub = parser.add_subparsers(dest="command", required=True)
    issue = sub.add_parser("issue-key", help="issue a new key (revokes the old one)")
    issue.add_argument("partner_id")
    issue.add_argument("--store", type=Path, default=DEFAULT_KEY_STORE)
    args = parser.parse_args(argv)
    if not _PARTNER_ID.fullmatch(args.partner_id):
        print("partner ID must be A-Z, 0-9 and '-', at most 40 characters")
        return 2
    key = PartnerKeyStore(args.store).issue(args.partner_id)
    print(f"New key for {args.partner_id}. It is shown once and stored only as a hash:")
    print(key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
