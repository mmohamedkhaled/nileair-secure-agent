"""Policy ingest (the code half of C-19): chunk, hash and embed the policy corpus.

    python -m retrieval.ingest policy/ --check   # validate; print counts and chunk hashes

CI runs it after a two-reviewer merge to ``policy/`` (Rinal wires the job, RG-21). Only the
CI identity may write the policy index (D4); until pgvector exists there is no persistent
index to write, so without ``--check`` the command refuses (exit 2) rather than pretend.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

from contracts.retrieval import ChunkSource
from retrieval.chunker import Doc, chunk_markdown, parse_front_matter
from retrieval.embedder import Embedder
from retrieval.embedder import from_env as embedder_from_env
from retrieval.index import InMemoryVectorIndex

POLICY_OWNER = "policy"


def load_policy_docs(root: Path) -> list[Doc]:
    docs = []
    for path in sorted(root.glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        raw = path.read_bytes()
        docs.append(
            parse_front_matter(
                raw.decode("utf-8"),
                fallback_id=f"policy/{path.stem}",
                file_sha256=hashlib.sha256(raw).hexdigest(),
            )
        )
    return docs


def build_policy_index(root: Path, embedder: Embedder) -> InMemoryVectorIndex:
    chunks = [c for d in load_policy_docs(root) for c in chunk_markdown(d, ChunkSource.POLICY)]
    index = InMemoryVectorIndex()
    vectors = embedder.embed_documents([c.text for c in chunks]) if chunks else []
    index.replace_owner(POLICY_OWNER, list(zip(chunks, vectors, strict=True)))
    return index


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest the NileAir policy corpus.")
    parser.add_argument("root", type=Path, help="the policy directory, e.g. policy/")
    parser.add_argument("--check", action="store_true", help="validate and print, write nothing")
    args = parser.parse_args(argv)
    docs = load_policy_docs(args.root)
    chunks = [c for d in docs for c in chunk_markdown(d, ChunkSource.POLICY)]
    if not args.check:  # RG-21: CI writes the policy index, as ci_pipeline only (C-19)
        import dbkit
        from retrieval.pg_index import PostgresVectorIndex

        try:
            embedder = embedder_from_env()
        except ImportError:
            print("the embedding model library is not installed: the policy index is written "
                  "only with the checked model (C-20)", file=sys.stderr)  # fmt: skip
            return 2
        vectors = embedder.embed_documents([c.text for c in chunks])
        index = PostgresVectorIndex(dbkit.connect_ci, "d4_policy.chunks")
        index.replace_owner("policy", list(zip(chunks, vectors, strict=True)))
        print(f"wrote policy index: files={len(docs)} chunks={len(chunks)}")
        return 0
    print(f"files={len(docs)} chunks={len(chunks)}")
    for chunk in chunks:
        print(f"{chunk.chunk_id} {chunk.sha256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
