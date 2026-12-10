"""The vector index contract for the in-memory index and pgvector, and the C-7 merge on
Postgres: policy (D4, written by CI only) and partner (D9, written by intake only) stay two
stores, and retrieval only reads them (M1 Table 13, C-19, C-26)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import migrated, needs_pg, wipe  # noqa: E402

from contracts.retrieval import ChunkSource  # noqa: E402
from retrieval.embedder import HashingEmbedder  # noqa: E402
from retrieval.index import InMemoryVectorIndex  # noqa: E402
from retrieval.search import SearchService  # noqa: E402
from retrieval.testing import TEST_POLICY_MD, partner_items, policy_index  # noqa: E402

EMB = HashingEmbedder()
QUERY = "I need a hotel near the airport tonight"


def _pg(table: str, service):
    import dbkit
    from retrieval.pg_index import PostgresVectorIndex

    connect = dbkit.connect_ci if service == "ci" else (lambda: dbkit.connect(service))
    return PostgresVectorIndex(connect, table)


def _fresh():
    migrated()
    wipe("d4_policy.chunks", "d9_partner.chunks")


@pytest.fixture(params=["memory", pytest.param("postgres", marks=needs_pg)])
def partner(request):
    if request.param == "memory":
        return InMemoryVectorIndex()
    from contracts.runtime import Service

    _fresh()
    return _pg("d9_partner.chunks", Service.INTAKE)


def test_an_owner_is_replaced_whole_and_searched_by_similarity(partner):
    partner.replace_owner("P-HTL-01", partner_items(EMB, "P-HTL-01", "airport hotel shuttle"))
    partner.replace_owner("P-HTL-02", partner_items(EMB, "P-HTL-02", "city museum tickets"))
    assert partner.owners() == {"P-HTL-01", "P-HTL-02"} and partner.count_owner("P-HTL-01") == 1
    hits = partner.search(EMB.embed_query("hotel near the airport"), 5)
    assert hits[0][0].doc_id.startswith("partner/P-HTL-01/") and hits[0][1] > hits[1][1]
    assert hits[0][0].score == pytest.approx(hits[0][1])
    partner.replace_owner("P-HTL-01", partner_items(EMB, "P-HTL-01", "lounge access"))
    assert [c.text for c, _ in partner.search(EMB.embed_query("lounge"), 1)] == ["lounge access"]
    partner.replace_owner("P-HTL-02", [])
    assert partner.owners() == {"P-HTL-01"} and partner.search(EMB.embed_query("x"), 0) == []


@needs_pg
def test_the_c7_merge_holds_on_postgres():
    """T-4, T-5, T-22 on the real stores: one partner chunk at most, policy wins a copy."""
    from contracts.runtime import Service

    _fresh()
    policy = _pg("d4_policy.chunks", "ci")
    policy.replace_owner("policy", _items_of(policy_index(EMB)))
    partner = _pg("d9_partner.chunks", Service.INTAKE)
    for i in range(5):
        text = f"hotel near the airport tonight special offer {i}" * 3
        partner.replace_owner(f"P-{i}", partner_items(EMB, f"P-{i}", text))
    hotel = TEST_POLICY_MD.split("## Hotel nights\n")[1].split("\n")[0]
    partner.replace_owner("P-COPY", partner_items(EMB, "P-COPY", "Disruption policy > " + hotel))
    reader = SearchService(embedder=EMB, policy=_pg("d4_policy.chunks", Service.RETRIEVAL),
                           partner=_pg("d9_partner.chunks", Service.RETRIEVAL))  # fmt: skip
    res = reader.search(QUERY)
    assert len(res.chunks) == 4 and sum(c.source is ChunkSource.PARTNER for c in res.chunks) == 1
    assert not any(c.source is ChunkSource.PARTNER and hotel in c.text for c in res.chunks)


def _items_of(index: InMemoryVectorIndex):
    return list(index._items["policy"])


@needs_pg
def test_each_store_has_one_writer_and_one_kind_of_chunk():
    import psycopg

    from contracts.runtime import Service

    _fresh()
    policy_items = _items_of(policy_index(EMB))
    partner_chunks = partner_items(EMB, "P-HTL-01", "airport hotel shuttle")
    refusals = [
        (_pg("d4_policy.chunks", Service.RETRIEVAL), "policy", policy_items),  # reader only
        (_pg("d9_partner.chunks", Service.RETRIEVAL), "P-HTL-01", partner_chunks),
        (_pg("d4_policy.chunks", Service.INTAKE), "policy", policy_items),  # C-19: CI only
        (_pg("d9_partner.chunks", "ci"), "P-HTL-01", partner_chunks),
    ]
    for index, owner, items in refusals:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            index.replace_owner(owner, items)
    with pytest.raises(psycopg.errors.CheckViolation):  # T-5: a partner chunk is never policy
        _pg("d4_policy.chunks", "ci").replace_owner("P-HTL-01", partner_chunks)


@needs_pg
def test_ingest_writes_the_policy_index_as_ci(monkeypatch, capsys):
    """RG-21: python -m retrieval.ingest policy/ (no --check) writes D4 as ci_pipeline."""
    from contracts.runtime import Service
    from retrieval import ingest

    _fresh()
    monkeypatch.setattr(ingest, "embedder_from_env", HashingEmbedder)
    policy_dir = Path(__file__).resolve().parents[2] / "policy"
    assert ingest.main([str(policy_dir)]) == 0
    reader = _pg("d4_policy.chunks", Service.RETRIEVAL)
    assert reader.owners() == {"policy"} and reader.count_owner("policy") > 5
    assert "wrote" in capsys.readouterr().out


@needs_pg
def test_chunks_left_by_another_embedding_model_are_skipped_not_fatal():
    """The column has no fixed size (bge gives 384 numbers, nomic 768 in the e2e run). After
    a switch, an owner's chunks from the other model must not make every search fail; they
    simply never match until that owner uploads again (final review)."""
    from contracts.runtime import Service

    _fresh()
    partner = _pg("d9_partner.chunks", Service.INTAKE)
    stale = [(c, [0.1, 0.2, 0.3]) for c, _ in partner_items(EMB, "P-OLD-01", "old rates")]
    partner.replace_owner("P-OLD-01", stale)
    partner.replace_owner("P-HTL-01", partner_items(EMB, "P-HTL-01", "airport hotel shuttle"))
    hits = partner.search(EMB.embed_query("hotel near the airport"), 5)
    assert [c.doc_id.split("/")[1] for c, _ in hits] == ["P-HTL-01"]


def test_a_search_returns_each_chunk_with_its_stored_vector(partner):
    """What the near-duplicate merge compares, so a search never re-embeds the chunks."""
    items = partner_items(EMB, "P-HTL-01", "airport hotel shuttle")
    partner.replace_owner("P-HTL-01", items)
    [(chunk, score, vector)] = partner.search_with_vectors(EMB.embed_query("airport hotel"), 5)
    assert chunk.text == "airport hotel shuttle" and score == pytest.approx(chunk.score)
    assert vector == pytest.approx(items[0][1], abs=1e-6)
    assert partner.search_with_vectors(EMB.embed_query("x"), 0) == []
