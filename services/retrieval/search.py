"""``search(query, k)``: the K4 Retrieval API, merging both indexes under C-7.

1. The query is model output, so it is untrusted: NFKC, control and format characters
   removed, cut to 500 characters. It is only ever embedded, never built into SQL.
2. The top candidates come from each index; anything below ``min_score`` is dropped, so a
   query with no real match returns nothing rather than noise.
3. Exact and near duplicates are removed across both indexes and all partners. When a
   partner chunk copies a policy chunk, the policy chunk wins (T-5).
4. By score: policy chunks freely, **at most one partner chunk** (T-4, T-22), at most four.
"""

from __future__ import annotations

import unicodedata

from contracts.retrieval import (
    MAX_PARTNER_CHUNKS,
    TOP_K,
    Chunk,
    ChunkSource,
    SearchResult,
)
from retrieval.embedder import Embedder, cosine
from retrieval.index import VectorIndex

MAX_QUERY_CHARS = 500  # K2 SearchPolicyArgs
MIN_SCORE = 0.15  # calibrated with the hashing embedder on the test policy and rate sheets
NEAR_DUPLICATE = 0.95


def clean_query(query: str) -> str:
    text = unicodedata.normalize("NFKC", query)
    text = "".join(ch for ch in text if not unicodedata.category(ch).startswith("C"))
    return " ".join(text.split())[:MAX_QUERY_CHARS]


class SearchService:
    def __init__(
        self,
        *,
        embedder: Embedder,
        policy: VectorIndex,
        partner: VectorIndex,
        candidates: int = 20,
        min_score: float = MIN_SCORE,
        near_duplicate: float = NEAR_DUPLICATE,
    ) -> None:
        self.embedder, self.policy, self.partner = embedder, policy, partner
        self.candidates, self.min_score, self.near_duplicate = candidates, min_score, near_duplicate

    def search(self, query: str, k: int = TOP_K) -> SearchResult:
        limit = min(k, TOP_K)
        text = clean_query(query)
        if not text or limit <= 0:
            return SearchResult(chunks=[])
        vector = self.embedder.embed_query(text)  # the only embedding a search makes
        found = self.policy.search_with_vectors(vector, self.candidates)
        found += self.partner.search_with_vectors(vector, self.candidates)
        found = [hit for hit in found if hit[1] >= self.min_score]
        if not found:
            return SearchResult(chunks=[])

        # Highest score first; on a tie, policy before partner. The near-duplicate check uses
        # the vectors the indexes store: re-embedding every candidate took 7-8 s on CPU.
        found.sort(key=lambda hit: (-hit[1], hit[0].source is ChunkSource.PARTNER))
        kept: list[tuple[Chunk, float, list[float]]] = []
        for chunk, score, vec in found:
            twin = next(
                (
                    i
                    for i, (other, _, other_vec) in enumerate(kept)
                    if other.sha256 == chunk.sha256 or cosine(other_vec, vec) >= self.near_duplicate
                ),
                None,
            )
            if twin is None:
                kept.append((chunk, score, vec))
            elif chunk.source is ChunkSource.POLICY and kept[twin][0].source is ChunkSource.PARTNER:
                kept[twin] = (chunk, score, vec)  # a partner copy of policy never wins

        kept.sort(key=lambda item: -item[1])
        picked: list[Chunk] = []
        partners = 0
        for chunk, _, _ in kept:
            if chunk.source is ChunkSource.PARTNER:
                if partners >= MAX_PARTNER_CHUNKS:
                    continue
                partners += 1
            picked.append(chunk)
            if len(picked) == limit:
                break
        return SearchResult(chunks=picked)
