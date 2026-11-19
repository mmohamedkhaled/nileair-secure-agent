"""K4 - Retrieval API. Provider: Ganna. Consumer: Khalil (gateway, for search_policy).

Status: DRAFT - Ganna to confirm by Fri 20 Nov 2026.

Two indexes written by different identities: policy (trusted, two-reviewer merge) and
partner (lower trust). Every chunk carries its source so the harness can label it.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field

TOP_K = 4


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


class Retrieval(Protocol):
    def search(self, query: str, k: int = TOP_K) -> SearchResult: ...
