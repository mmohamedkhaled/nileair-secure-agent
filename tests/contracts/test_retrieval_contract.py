"""K4: a search result may hold at most one partner chunk (C-7, T-4, T-22)."""

import pytest
from pydantic import ValidationError

from contracts.fakes.retrieval import FakeRetrieval, make_chunk
from contracts.retrieval import ChunkSource, SearchResult


def test_two_partner_chunks_are_rejected():
    p1 = make_chunk("partner/a#1", "hotel a", ChunkSource.PARTNER)
    p2 = make_chunk("partner/b#1", "hotel b", ChunkSource.PARTNER)
    with pytest.raises(ValidationError, match="at most one partner chunk"):
        SearchResult(chunks=[p1, p2])


def test_fake_returns_at_most_one_partner_chunk():
    chunks = [
        make_chunk(f"partner/p{i}#1", "hotel near airport", ChunkSource.PARTNER) for i in range(3)
    ]
    chunks.append(make_chunk("policy/hotels#1", "hotel near airport policy"))
    res = FakeRetrieval(chunks).search("hotel near airport")
    assert sum(c.source is ChunkSource.PARTNER for c in res.chunks) == 1
    assert any(c.source is ChunkSource.POLICY for c in res.chunks)
