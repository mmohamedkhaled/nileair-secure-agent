"""Vector indexes: in memory now, pgvector later (RG-18) behind the same methods.

Policy (D4) and partner (D9) are two separate instances, written by different identities.
Chunks are grouped by owner ("policy", or a partner ID), and an owner's chunks are only ever
replaced all at once: a partner can never touch another partner's chunks (C-26).
"""

from __future__ import annotations

from typing import Protocol

from contracts.retrieval import Chunk
from retrieval.embedder import cosine

Item = tuple[Chunk, list[float]]


class VectorIndex(Protocol):
    def replace_owner(self, owner: str, items: list[Item]) -> None: ...
    def search(self, vector: list[float], n: int) -> list[tuple[Chunk, float]]: ...
    def count_owner(self, owner: str) -> int: ...
    def owners(self) -> set[str]: ...


class InMemoryVectorIndex:
    def __init__(self) -> None:
        self._items: dict[str, list[Item]] = {}

    def replace_owner(self, owner: str, items: list[Item]) -> None:
        if items:
            self._items[owner] = list(items)  # one assignment: readers see old or new, never half
        else:
            self._items.pop(owner, None)

    def search(self, vector: list[float], n: int) -> list[tuple[Chunk, float]]:
        if n <= 0:
            return []
        scored = [(c, cosine(vector, v)) for items in self._items.values() for c, v in items]
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return [(c.model_copy(update={"score": s}), s) for c, s in scored[:n]]

    def count_owner(self, owner: str) -> int:
        return len(self._items.get(owner, []))

    def owners(self) -> set[str]:
        return set(self._items)
