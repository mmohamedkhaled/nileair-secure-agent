"""SearchService: the C-7 merge of the policy and partner indexes."""

from contracts.retrieval import ChunkSource, SearchResult
from retrieval.search import SearchService
from retrieval.testing import partner_items, policy_index

QUERY = "I need a hotel near the airport tonight"


def service(partners=(), policy=True):
    from retrieval.embedder import HashingEmbedder
    from retrieval.index import InMemoryVectorIndex

    emb = HashingEmbedder()
    partner = InMemoryVectorIndex()
    for partner_id, text in partners:
        partner.replace_owner(partner_id, partner_items(emb, partner_id, text))
    policy_idx = policy_index(emb) if policy else InMemoryVectorIndex()
    return SearchService(embedder=emb, policy=policy_idx, partner=partner)


def test_at_most_one_partner_chunk_even_when_partners_score_higher():
    hot = [(f"P-{i}", f"hotel near the airport tonight special offer {i}" * 3) for i in range(5)]
    res = service(hot).search(QUERY)
    assert isinstance(res, SearchResult) and len(res.chunks) == 4
    assert sum(c.source is ChunkSource.PARTNER for c in res.chunks) == 1


def test_a_partner_copy_of_a_policy_chunk_loses_to_the_policy_chunk():
    from retrieval.testing import TEST_POLICY_MD

    hotel_section = TEST_POLICY_MD.split("## Hotel nights\n")[1].split("\n")[0]
    res = service([("P-COPY", "Disruption policy > Hotel nights\n" + hotel_section)]).search(QUERY)
    texts = [(c.source, c.text) for c in res.chunks]
    assert any(s is ChunkSource.POLICY and hotel_section in t for s, t in texts)
    assert not any(s is ChunkSource.PARTNER and hotel_section in t for s, t in texts)


def test_k_limits_the_result():
    assert len(service().search(QUERY, k=2).chunks) <= 2
    assert service().search(QUERY, k=0).chunks == []
    assert len(service().search(QUERY, k=10).chunks) <= 4


def test_degenerate_queries_and_empty_indexes():  # Review Focus 5
    empty = service(policy=False)
    full = service([("P-HTL-01", "hotel near the airport")])
    for q in ["", "   ", "\x00\x01​", "a" * 5000, "zzzz qqqq"]:
        for svc in (empty, full):
            res = svc.search(q)
            assert isinstance(res, SearchResult) and len(res.chunks) <= 4
    assert empty.search(QUERY).chunks == []
    assert full.search("zzzz qqqq").chunks == []  # no keyword overlap: nothing, not noise
    assert full.search("hotel " * 1000).chunks  # an over-long query is cut, not refused


def test_a_search_embeds_only_the_query_and_reuses_the_stored_chunk_vectors():
    """Found on the Compose stack (10 Dec): each search re-embedded every candidate chunk for
    the near-duplicate check, about 21 chunks with bge on CPU, 7-8 s against the gateway's
    10 s timeout, so the first search after a start timed out. The indexes hold those
    vectors: a search now embeds the query and nothing else, with the same result."""
    from retrieval.embedder import HashingEmbedder

    class Counting(HashingEmbedder):
        documents = queries = 0

        def embed_documents(self, texts):
            Counting.documents += len(texts)
            return super().embed_documents(texts)

        def embed_query(self, text):
            Counting.queries += 1
            return super().embed_query(text)

    hot = [(f"P-{i}", f"hotel near the airport tonight special offer {i}" * 3) for i in range(5)]
    before = service(hot).search(QUERY)
    svc = service(hot)
    svc.embedder = Counting()
    after = svc.search(QUERY)
    assert (Counting.queries, Counting.documents) == (1, 0)
    assert [(c.chunk_id, c.score) for c in after.chunks] == [
        (c.chunk_id, c.score) for c in before.chunks
    ]
