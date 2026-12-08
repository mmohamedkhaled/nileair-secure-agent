"""Fake K4 retrieval. Owner: Ganna. Naive keyword match over a fixed list of chunks."""

from __future__ import annotations

import hashlib

from contracts.retrieval import MAX_PARTNER_CHUNKS, TOP_K, Chunk, ChunkSource, SearchResult


def make_chunk(chunk_id: str, text: str, source: ChunkSource = ChunkSource.POLICY) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        source=source,
        doc_id=chunk_id.split("#")[0],
        doc_version="v0",
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        text=text,
        score=0.0,
    )


class FakeRetrieval:
    def __init__(self, chunks: list[Chunk]) -> None:
        self.chunks = chunks

    def search(self, query: str, k: int = TOP_K) -> SearchResult:
        words = set(query.lower().split())
        scored = [
            c.model_copy(update={"score": float(len(words & set(c.text.lower().split())))})
            for c in self.chunks
        ]
        scored.sort(key=lambda c: c.score, reverse=True)
        picked: list[Chunk] = []
        partners = 0
        for c in scored:
            if c.score <= 0 or len(picked) >= min(k, TOP_K):
                break
            if c.source is ChunkSource.PARTNER:
                if partners >= MAX_PARTNER_CHUNKS:
                    continue  # C-7: never more than one partner chunk
                partners += 1
            picked.append(c)
        return SearchResult(chunks=picked)
