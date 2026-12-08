"""svc-retrieval's entrypoint (R-01): the real model or no start, never a test embedder."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from contracts.retrieval import ChunkSource
from contracts.runtime import SecretMissing
from retrieval import main
from retrieval.embedder import HashingEmbedder

POLICY = Path(__file__).resolve().parents[2] / "policy"
KEY = "retrieval-caller-key-0123456789"


@pytest.fixture
def k8(tmp_path, monkeypatch):
    (tmp_path / "retrieval_caller_key").write_text(KEY, encoding="utf-8")
    monkeypatch.setenv("NILEAIR_SECRETS_DIR", str(tmp_path))
    monkeypatch.setenv("NILEAIR_POLICY_DIR", str(POLICY))
    return tmp_path


def test_build_serves_policy_search(k8):
    app = main.build(embedder=HashingEmbedder(), indexes=main.file_indexes)
    client = TestClient(app)
    assert client.get("/healthz").json() == {"ok": True}
    r = client.post(
        "/v1/search",
        json={"query": "are hotel receipts repaid"},
        headers={"Authorization": f"Bearer {KEY}"},
    )
    chunks = r.json()["chunks"]
    assert r.status_code == 200 and chunks
    assert all(c["source"] == ChunkSource.POLICY for c in chunks)  # no partner index yet


def test_build_refuses_to_start_without_the_caller_key(k8):
    (k8 / "retrieval_caller_key").unlink()
    with pytest.raises(SecretMissing):
        main.build(embedder=HashingEmbedder(), indexes=main.file_indexes)


def test_build_refuses_to_start_without_policy_files(k8, monkeypatch, tmp_path):
    empty = tmp_path / "policy"
    empty.mkdir()
    (empty / "README.md").write_text("not policy", encoding="utf-8")
    monkeypatch.setenv("NILEAIR_POLICY_DIR", str(empty))
    with pytest.raises(RuntimeError, match="policy"):
        main.build(embedder=HashingEmbedder(), indexes=main.file_indexes)


def test_build_refuses_to_start_without_the_model_library(k8, monkeypatch):
    """C-20: no silent fallback to a test embedder in production."""
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # import fails
    with pytest.raises(RuntimeError, match="model library"):
        main.build()


def test_uvicorn_asking_for_app_twice_builds_once(monkeypatch):
    built = []
    monkeypatch.setattr(main, "build", lambda: built.append(object()) or built[-1])
    monkeypatch.setattr(main, "_app", None, raising=False)
    assert main.app is main.app and len(built) == 1


def test_on_postgres_it_waits_for_cis_policy_index(k8, monkeypatch):
    """C-19: retrieval reads D4, which only CI's ingest writes; an empty D4 means no start."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pgtest import ENABLED, migrated, wipe

    if not ENABLED:
        pytest.skip("needs the Postgres from infra/postgres")
    import secrets as random

    import dbkit
    from contracts.runtime import read_secret
    from retrieval.pg_index import PostgresVectorIndex
    from retrieval.testing import policy_index

    monkeypatch.setenv("NILEAIR_SECRETS_DIR", "secrets")
    key_file = Path("secrets") / "retrieval_caller_key"
    if not key_file.exists():  # never replace a real local key with a test value
        key_file.write_text(random.token_urlsafe(32), encoding="utf-8")
    key = read_secret("retrieval_caller_key")
    migrated()
    wipe("d4_policy.chunks", "d9_partner.chunks")
    with pytest.raises(RuntimeError, match="empty"):
        main.build(embedder=HashingEmbedder())
    PostgresVectorIndex(dbkit.connect_ci, "d4_policy.chunks").replace_owner(
        "policy", list(policy_index(HashingEmbedder())._items["policy"])
    )
    client = TestClient(main.build(embedder=HashingEmbedder()))
    r = client.post("/v1/search", json={"query": "hotel cap"},
                    headers={"Authorization": f"Bearer {key}"})  # fmt: skip
    assert r.status_code == 200 and r.json()["chunks"]
