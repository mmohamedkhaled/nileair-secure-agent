"""The vector indexes in Postgres with pgvector: D4 policy and D9 partner (C-7, C-26).

Owner: Ganna. Same methods as ``retrieval.index.InMemoryVectorIndex``, on one table each:
``d4_policy.chunks`` (written by ci_pipeline only, C-19) or ``d9_partner.chunks`` (written
by svc_intake only). svc_retrieval reads both. ``replace_owner`` swaps an owner's chunks in
one transaction, so a reader sees the old set or the new one, never half. Search is cosine
similarity (pgvector's ``<=>``); the query vector is sent as a bound parameter, never built
into the SQL text. The column has no fixed size (bge 384, nomic 768 in the e2e run), so a
search compares only chunks of the query's size: chunks left by another embedding model are
skipped, not fatal, until their owner uploads again.
"""

from __future__ import annotations

from collections.abc import Callable

import psycopg

from contracts.retrieval import Chunk
from retrieval.index import Hit, Item

TABLES = frozenset({"d4_policy.chunks", "d9_partner.chunks"})
_COLS = ("chunk_id", "source", "doc_id", "doc_version", "sha256", "text")


def _vector(values: list[float]) -> str:
    return "[" + ",".join(f"{float(x):.9g}" for x in values) + "]"


def _floats(text: str) -> list[float]:
    """pgvector's text form, "[0.1,-2e-05,...]", back to floats."""
    return [float(x) for x in text.strip("[]").split(",")] if text.strip("[]") else []


class PostgresVectorIndex:
    def __init__(self, connect: Callable[[], psycopg.Connection], table: str) -> None:
        if table not in TABLES:
            raise ValueError("unknown index table")
        self._connect, self._table = connect, table

    def replace_owner(self, owner: str, items: list[Item]) -> None:
        with self._connect() as conn, conn.transaction():
            conn.execute(f"DELETE FROM {self._table} WHERE owner = %s", (owner,))  # noqa: S608 - fixed tables
            for position, (chunk, vector) in enumerate(items):
                conn.execute(
                    f"INSERT INTO {self._table} (owner, position, {', '.join(_COLS)}, embedding) "  # noqa: S608
                    f"VALUES (%s, %s, {', '.join(['%s'] * len(_COLS))}, %s::vector)",
                    [owner, position, *(_value(chunk, c) for c in _COLS), _vector(vector)],
                )

    def search(self, vector: list[float], n: int) -> list[tuple[Chunk, float]]:
        return [(c, s) for c, s, _ in self.search_with_vectors(vector, n)]

    def search_with_vectors(self, vector: list[float], n: int) -> list[Hit]:
        """Each chunk with its stored vector, as text (no pgvector package): the merge compares
        chunks by these, so a search never re-embeds them."""
        if n <= 0:
            return []
        query = _vector(vector)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {', '.join(_COLS)}, embedding::text, "  # noqa: S608
                f"1 - (embedding <=> %s::vector) AS score "
                f"FROM {self._table} WHERE vector_dims(embedding) = %s "  # this model's only
                f"ORDER BY embedding <=> %s::vector, owner, position LIMIT %s",
                (query, len(vector), query, n),
            ).fetchall()
        out = []
        for row in rows:
            score = float(row[-1])
            fields = dict(zip(_COLS, row[:-2], strict=True))
            out.append((Chunk(**fields, score=score), score, _floats(row[-2])))
        return out

    def count_owner(self, owner: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT count(*) FROM {self._table} WHERE owner = %s",  # noqa: S608
                (owner,),
            ).fetchone()
        return row[0]

    def owners(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute(f"SELECT DISTINCT owner FROM {self._table}").fetchall()  # noqa: S608
        return {r[0] for r in rows}


def _value(chunk: Chunk, column: str):
    value = getattr(chunk, column)
    return value.value if column == "source" else value
