"""Chunking policy Markdown by heading, and partner text by paragraph (M1 R4)."""

import hashlib

import pytest
from retrieval.chunker import Doc, approx_tokens, chunk_markdown, chunk_plain, parse_front_matter

from contracts.retrieval import ChunkSource

POLICY = """---
doc_id: policy/hotels
version: v4
---
# Hotels
## Partner hotels
Passengers on a cancelled overnight flight get one night at a partner hotel.
## Meals
Meal vouchers cover breakfast at partner airport outlets.
"""


def test_front_matter_is_read_and_stripped():
    doc = parse_front_matter(POLICY, fallback_id="policy/x", file_sha256="f" * 64)
    assert (doc.doc_id, doc.version) == ("policy/hotels", "v4")
    assert "doc_id:" not in doc.text and doc.text.lstrip().startswith("# Hotels")


def test_missing_front_matter_uses_the_fallbacks():
    doc = parse_front_matter("# Taxis\nKeep the receipt.", fallback_id="policy/taxis",
                             file_sha256="abcdef0123456789" + "0" * 48)  # fmt: skip
    assert (doc.doc_id, doc.version) == ("policy/taxis", "abcdef012345")


def test_unsafe_ids_are_refused():
    with pytest.raises(ValueError):
        Doc("bad id!", "v1", "x")
    with pytest.raises(ValueError):
        Doc("policy/ok", "v 1", "x")


def test_headings_split_and_keep_their_path():
    doc = parse_front_matter(POLICY, fallback_id="policy/x", file_sha256="f" * 64)
    chunks = chunk_markdown(doc, ChunkSource.POLICY)
    assert len(chunks) == 2
    assert (
        chunks[0].text.startswith("Hotels > Partner hotels") and "partner hotel" in chunks[0].text
    )
    assert chunks[1].text.startswith("Hotels > Meals")
    assert [c.chunk_id for c in chunks] == ["policy/hotels:0", "policy/hotels:1"]
    for c in chunks:
        assert c.source is ChunkSource.POLICY and c.doc_version == "v4" and c.score == 0.0
        assert c.sha256 == hashlib.sha256(c.text.encode("utf-8")).hexdigest()


def test_long_sections_split_with_overlap():
    words = [f"w{i}" for i in range(1000)]
    doc = Doc("policy/long", "v1", "# Long\n" + " ".join(words))
    chunks = chunk_markdown(doc, ChunkSource.POLICY)
    assert len(chunks) >= 3
    first, second = chunks[0].text.split(), chunks[1].text.split()
    assert all(approx_tokens(c.text) <= 420 for c in chunks)  # ~400 tokens plus the heading
    overlap = set(first[-38:]) & set(second)
    assert len(overlap) >= 30  # about 50 tokens of overlap


def test_text_is_capped_and_plain_chunking_works():
    doc = Doc("partner/P-HTL-01/abc", "abc", "para one " * 10 + "\n\n" + "x" * 9000)
    chunks = chunk_plain(doc, ChunkSource.PARTNER)
    assert all(len(c.text) <= 4000 for c in chunks)
    assert all(c.source is ChunkSource.PARTNER for c in chunks)
    assert chunks[0].text.startswith("para one")


def test_approx_tokens():
    assert approx_tokens("") == 0 and approx_tokens("one two three") == 4
