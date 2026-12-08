"""svc-retrieval's HTTP app (R-01): the gateway's search door and a health check.

    GET  /healthz
    POST /v1/search   internal, for svc-gateway only (caller key)
                      {"query": "<1..500 characters>", "k": 1..4}  ->  K4 SearchResult JSON

The query is model output, so untrusted (RG-16): it is held to K2's 500 characters and used
only as an embedding input. The caller key is mounted into svc-gateway and svc-retrieval
alone, and compared in constant time; a missing or wrong key gets 401 with no hint. The C-7
merge (at most one partner chunk, labelled) happens in ``SearchService``, and ``SearchResult``
itself refuses a second partner chunk.
"""

from __future__ import annotations

import hmac

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from contracts.retrieval import TOP_K, Retrieval

MAX_SEARCH_REQUEST_BYTES = 8 * 1024  # 500 characters, at most 4 bytes each, plus the JSON
_HEADERS = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)  # K2 SearchPolicyArgs
    k: int = Field(default=TOP_K, ge=1, le=TOP_K)


def _reply(status: int, body: dict) -> Response:
    return JSONResponse(body, status_code=status, headers=_HEADERS)


def create_retrieval_app(*, search: Retrieval, caller_key: str) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    expected = caller_key.encode()

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True}

    @app.post("/v1/search")
    async def search_policy(request: Request) -> Response:
        auth = request.headers.get("authorization", "")
        given = auth[7:] if auth.startswith("Bearer ") else ""
        if not hmac.compare_digest(given.encode(), expected):
            return _reply(401, {"error": "unauthorized"})
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > MAX_SEARCH_REQUEST_BYTES:
            return _reply(413, {"error": "too_large"})
        raw = await request.body()
        if len(raw) > MAX_SEARCH_REQUEST_BYTES:
            return _reply(413, {"error": "too_large"})
        try:
            req = SearchRequest.model_validate_json(raw)
        except ValidationError:
            return _reply(422, {"error": "bad_request"})
        result = await run_in_threadpool(search.search, req.query, req.k)
        return _reply(200, result.model_dump(mode="json"))

    return app
