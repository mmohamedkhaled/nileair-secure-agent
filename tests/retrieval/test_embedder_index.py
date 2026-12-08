"""The embedder interface (a hashing stand-in for tests) and the in-memory vector index."""

import math

import pytest

from contracts.retrieval import ChunkSource
from retrieval.chunker import Doc, chunk_plain
from retrieval.embedder import HashingEmbedder, cosine
from retrieval.index import InMemoryVectorIndex

EMB = HashingEmbedder()


def items(owner_text_pairs, source=ChunkSource.PARTNER):
    out = []
    for owner, text in owner_text_pairs:
        chunk = chunk_plain(Doc(f"partner/{owner}/x", "v1", text), source)[0]
        out.append((chunk, EMB.embed_documents([chunk.text])[0]))
    return out


def test_hashing_embedder_is_deterministic_unit_length_and_meaningful():
    a = EMB.embed_query("hotel voucher airport")
    assert a == EMB.embed_query("hotel voucher airport") and len(a) == 384
    assert math.isclose(sum(x * x for x in a), 1.0, rel_tol=1e-9)
    near = EMB.embed_documents(["airport hotel voucher policy"])[0]
    far = EMB.embed_documents(["taxi receipt reimbursement"])[0]
    assert cosine(a, near) > cosine(a, far)
    assert EMB.embed_query("") == [0.0] * 384  # nothing to embed stays all-zero


def test_replace_owner_touches_only_that_owner():
    index = InMemoryVectorIndex()
    index.replace_owner("P-HTL-01", items([("P-HTL-01", "Lotus hotel near the airport")]))
    index.replace_owner("P-HTL-02", items([("P-HTL-02", "Sahara hotel with shuttle")]))
    index.replace_owner("P-HTL-01", items([("P-HTL-01", "Lotus hotel, new rates")]))
    assert index.count_owner("P-HTL-01") == 1 and index.count_owner("P-HTL-02") == 1
    assert index.owners() == {"P-HTL-01", "P-HTL-02"}
    texts = [c.text for c, _ in index.search(EMB.embed_query("hotel"), 10)]
    assert "Lotus hotel, new rates" in texts and "Lotus hotel near the airport" not in texts


def test_search_orders_by_score_and_sets_it():
    index = InMemoryVectorIndex()
    index.replace_owner("policy", items([("a", "taxi receipts are repaid as travel credit"),
                                         ("b", "partner hotel for one night near the airport")],
                                        ChunkSource.POLICY))  # fmt: skip
    hits = index.search(EMB.embed_query("hotel near the airport"), 2)
    assert [h[0].text.startswith("partner hotel") for h in hits] == [True, False]
    assert hits[0][1] >= hits[1][1] and hits[0][0].score == hits[0][1]
    assert index.search(EMB.embed_query("hotel"), 0) == []


def test_bge_embedder_needs_the_optional_extra():
    pytest.importorskip("sentence_transformers")
    from retrieval.embedder import BgeEmbedder

    assert BgeEmbedder.REPO_ID == "BAAI/bge-small-en-v1.5"
