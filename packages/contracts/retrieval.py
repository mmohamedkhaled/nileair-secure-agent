"""K4 - Retrieval API. Provider: Ganna. Consumer: Khalil (gateway, for search_policy).

Status: CONFIRMED by Ganna, 4 Dec 2026. Changed 4 Dec, additively, pending Khalil's approval
(RG-13): a result may hold at most one partner chunk.

Two indexes written by different identities: policy (trusted, two-reviewer merge) and
partner (lower trust). Every chunk carries its source so the harness can label it.

- ``doc_id`` and ``doc_version`` use only ``A-Z a-z 0-9 . _ : # / -``, at most 80
  characters: the harness keeps only those characters of ``doc_id#doc_version``.
- ``text`` is at most 4,000 characters.
- The query is model output, so it is untrusted: the provider never builds SQL from it.
- At most ``MAX_PARTNER_CHUNKS`` partner chunk per result (C-7): a flood of partner
  chunks can never crowd policy out of the top four (T-22), and one injected rate sheet
  reaches the agent at most once per search (T-4).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field, model_validator

TOP_K = 4
MAX_PARTNER_CHUNKS = 1


class ChunkSource(StrEnum):
    POLICY = "policy"
    PARTNER = "partner"


class Chunk(BaseModel):
    chunk_id: str
    source: ChunkSource
    doc_id: str
    doc_version: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    text: str = Field(max_length=4000)
    score: float


class SearchResult(BaseModel):
    chunks: list[Chunk] = Field(max_length=TOP_K)

    @model_validator(mode="after")
    def _at_most_one_partner_chunk(self) -> SearchResult:
        if sum(c.source is ChunkSource.PARTNER for c in self.chunks) > MAX_PARTNER_CHUNKS:
            raise ValueError("at most one partner chunk")
        return self


class Retrieval(Protocol):
    def search(self, query: str, k: int = TOP_K) -> SearchResult: ...
