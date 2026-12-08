"""svc-retrieval's internal search door and the gateway's client (R-01, RG-16 update)."""

import json
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from contracts.retrieval import Chunk, ChunkSource, SearchResult
from retrieval.client import HttpRetrieval, RetrievalUnavailable
from retrieval.service import create_retrieval_app

KEY = "retrieval-caller-key-for-tests-0123456789"
AUTH = {"Authorization": f"Bearer {KEY}"}


def chunk(n: int, source: ChunkSource = ChunkSource.POLICY) -> Chunk:
    return Chunk(chunk_id=f"c{n}", doc_id="receipts", doc_version="2026-12-07", source=source,
                 sha256=f"{n:x}" * 64, text=f"text {n}", score=0.9 - n / 10)  # fmt: skip


RESULT = SearchResult(chunks=[chunk(1), chunk(2), chunk(3, ChunkSource.PARTNER)])


class RecordingSearch:
    def __init__(self) -> None:
        self.calls = []

    def search(self, query, k=4):
        self.calls.append((query, k))
        return RESULT


@pytest.fixture
def door():
    search = RecordingSearch()
    return TestClient(create_retrieval_app(search=search, caller_key=KEY)), search


def via(test_client):
    def send(request, timeout):
        path = urllib.parse.urlsplit(request.full_url).path
        r = test_client.request(
            request.get_method(), path, content=request.data, headers=dict(request.header_items())
        )
        return r.status_code, r.content

    return send


def test_health_and_no_api_explorer(door):
    client, _ = door
    assert client.get("/healthz").json() == {"ok": True}
    assert client.get("/docs").status_code == 404


def test_a_search_needs_the_callers_key(door):
    client, search = door
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": f"Bearer {KEY}!"}):
        r = client.post("/v1/search", json={"query": "hotel"}, headers=headers)
        assert r.status_code == 401 and r.json() == {"error": "unauthorized"}
    assert search.calls == []


@pytest.mark.parametrize(
    "bad",
    [
        {"query": "x" * 501},  # K2 SearchPolicyArgs: at most 500 characters
        {"query": ""},
        {"query": "hotel", "k": 0},
        {"query": "hotel", "k": 5},
        {"query": "hotel", "sql": "DROP TABLE"},
    ],
)
def test_malformed_searches_are_refused(door, bad):
    client, search = door
    r = client.post("/v1/search", json=bad, headers=AUTH)
    assert r.status_code == 422 and r.json() == {"error": "bad_request"} and search.calls == []


def test_an_oversized_search_body_is_refused(door):
    client, search = door
    r = client.post("/v1/search", content=b"x" * 20_000, headers=AUTH)
    assert r.status_code == 413 and search.calls == []


def test_the_gateways_client_round_trip(door):
    client, search = door
    retrieval = HttpRetrieval("http://svc-retrieval:8000", KEY, send=via(client))
    assert retrieval.search("hotel receipts", k=3) == RESULT
    assert search.calls == [("hotel receipts", 3)]


def test_client_refuses_a_reply_with_two_partner_chunks():
    forged = {"chunks": [chunk(1, ChunkSource.PARTNER).model_dump(mode="json"),
                         chunk(2, ChunkSource.PARTNER).model_dump(mode="json")]}  # fmt: skip
    retrieval = HttpRetrieval(
        "http://svc-retrieval:8000", KEY, send=lambda r, t: (200, json.dumps(forged).encode())
    )
    with pytest.raises(RetrievalUnavailable):
        retrieval.search("hotel")


@pytest.mark.parametrize(
    "transport",
    [
        lambda request, timeout: (_ for _ in ()).throw(OSError("connection refused")),
        lambda request, timeout: (503, b""),
        lambda request, timeout: (200, b"not json"),
    ],
)
def test_the_client_raises_when_retrieval_fails(transport):
    """The gateway turns any exception into a refused call (INTERNAL_ERROR): fail closed."""
    with pytest.raises(RetrievalUnavailable):
        HttpRetrieval("http://svc-retrieval:8000", KEY, send=transport).search("hotel")


def test_the_client_is_built_from_k8_settings(tmp_path, monkeypatch):
    (tmp_path / "retrieval_caller_key").write_text(KEY, encoding="utf-8")
    monkeypatch.setenv("NILEAIR_SECRETS_DIR", str(tmp_path))
    monkeypatch.setenv("NILEAIR_RETRIEVAL_URL", "http://retrieval.internal:8000/")
    retrieval = HttpRetrieval.from_env()
    assert retrieval.url == "http://retrieval.internal:8000/v1/search"
    assert retrieval.caller_key == KEY


def test_the_client_logs_why_retrieval_failed(caplog):
    caplog.set_level("WARNING", logger="gateway")
    retrieval = HttpRetrieval("http://svc-retrieval:8000", KEY, send=lambda r, t: (401, b""))
    with pytest.raises(RetrievalUnavailable):
        retrieval.search("hotel")
    assert "cause=http_401" in caplog.text and KEY not in caplog.text and "hotel" not in caplog.text


def test_the_health_check_never_waits_for_search_work(door):
    import inspect

    client, _ = door
    endpoint = next(r.endpoint for r in client.app.routes if getattr(r, "path", "") == "/healthz")
    assert inspect.iscoroutinefunction(endpoint)
