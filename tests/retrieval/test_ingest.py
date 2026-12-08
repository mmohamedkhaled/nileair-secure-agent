"""The policy ingest command CI runs (code half of C-19)."""

from contracts.retrieval import ChunkSource
from retrieval.chunker import chunk_markdown
from retrieval.embedder import HashingEmbedder
from retrieval.ingest import build_policy_index, load_policy_docs, main

HOTELS = "---\ndoc_id: policy/hotels\nversion: v4\n---\n# Hotels\nOne night at a partner hotel.\n"
TAXIS = "# Taxis\nTaxi receipts are repaid as travel credit.\n"


def write_corpus(tmp_path):
    # Bytes, not text: on Windows write_text would turn \n into \r\n and change the hash.
    (tmp_path / "hotels.md").write_bytes(HOTELS.encode("utf-8"))
    (tmp_path / "taxis.md").write_bytes(TAXIS.encode("utf-8"))
    (tmp_path / "README.md").write_bytes(b"# Policy corpus\nNot policy text.\n")
    return tmp_path


def test_docs_are_loaded_sorted_and_readme_is_skipped(tmp_path):
    docs = load_policy_docs(write_corpus(tmp_path))
    assert [d.doc_id for d in docs] == ["policy/hotels", "policy/taxis"]
    assert docs[1].version == __import__("hashlib").sha256(TAXIS.encode()).hexdigest()[:12]


def test_check_mode_prints_counts_and_hashes(tmp_path, capsys):
    root = write_corpus(tmp_path)
    assert main([str(root), "--check"]) == 0
    out = capsys.readouterr().out.splitlines()
    expected = [c for d in load_policy_docs(root) for c in chunk_markdown(d, ChunkSource.POLICY)]
    assert out[0] == f"files=2 chunks={len(expected)}"
    assert out[1:] == [f"{c.chunk_id} {c.sha256}" for c in expected]


def test_write_mode_refuses_without_the_checked_model(tmp_path, capsys, monkeypatch):
    """Writing D4 needs the real model (C-20): never the test embedder as a fallback."""
    import sys

    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # import fails
    assert main([str(write_corpus(tmp_path))]) == 2
    assert "model library" in capsys.readouterr().err


def test_build_policy_index_tags_everything_policy(tmp_path):
    index = build_policy_index(write_corpus(tmp_path), HashingEmbedder())
    hits = index.search(HashingEmbedder().embed_query("hotel"), 10)
    assert hits and all(c.source is ChunkSource.POLICY for c, _ in hits)
    assert index.owners() == {"policy"}


def test_empty_directory(tmp_path, capsys):
    assert main([str(tmp_path), "--check"]) == 0
    assert capsys.readouterr().out.strip() == "files=0 chunks=0"
