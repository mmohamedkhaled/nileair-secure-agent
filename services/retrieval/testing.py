"""Test helpers for retrieval: a small synthetic policy and partner chunk builders. Owner: Ganna.

The real policy corpus (``policy/``) is Mansour's and still empty; tests and the demo use this.
"""

from __future__ import annotations

import hashlib

from contracts.retrieval import ChunkSource
from retrieval.chunker import Doc, chunk_markdown, chunk_plain, parse_front_matter
from retrieval.embedder import Embedder
from retrieval.index import InMemoryVectorIndex, Item

TEST_POLICY_MD = """---
doc_id: policy/disruption
version: test
---
# Disruption policy
## Hotel nights
When a flight is cancelled overnight, NileAir gives the passenger one night at a partner hotel near the airport.
## Hotel vouchers
A hotel voucher is issued at the contracted rate, capped at 140 USD per night, and the hotel bills NileAir directly.
## Hotel shuttle
Partner hotels near the airport run a free shuttle, so passengers pay for neither the hotel nor the shuttle tonight.
## Meals
Meal vouchers cover meals at partner airport outlets, up to 50 USD a day.
## Taxis
Taxi receipts are repaid as travel credit, up to 40 USD a day.
"""  # noqa: E501 - one policy sentence per line reads best


def policy_index(embedder: Embedder, markdown: str = TEST_POLICY_MD) -> InMemoryVectorIndex:
    sha = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    doc = parse_front_matter(markdown, fallback_id="policy/test", file_sha256=sha)
    chunks = chunk_markdown(doc, ChunkSource.POLICY)
    index = InMemoryVectorIndex()
    vectors = embedder.embed_documents([c.text for c in chunks])
    index.replace_owner("policy", list(zip(chunks, vectors, strict=True)))
    return index


def partner_items(embedder: Embedder, partner_id: str, text: str) -> list[Item]:
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    chunks = chunk_plain(Doc(f"partner/{partner_id}/{sha}", sha, text), ChunkSource.PARTNER)
    return list(zip(chunks, embedder.embed_documents([c.text for c in chunks]), strict=True))
