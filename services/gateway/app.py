"""HTTP face of the gateway: ``POST /v1/tool-calls`` (K2). Owner: Khalil.

The harness is the only caller (network rule in Compose, K8). Bodies over 16 KB are refused
before parsing; a malformed body gets a fixed 400 that says nothing about why, and the token
is never logged or echoed. Every well-formed call, allowed or not, goes through
``Gateway.call`` and is audited there.
"""

from __future__ import annotations

from fastapi import FastAPI, Request, Response
from pydantic import ValidationError

from contracts.tool_calls import ToolCallRequest
from gateway.gateway import Gateway

MAX_BODY_BYTES = 16 * 1024


def create_app(gateway: Gateway) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/v1/tool-calls")
    async def tool_calls(request: Request) -> Response:
        declared = request.headers.get("content-length", "0")
        if not declared.isdigit() or int(declared) > MAX_BODY_BYTES:
            return _json(413, '{"detail":"too large"}')
        body = b""
        async for chunk in request.stream():  # a lying Content-Length is still capped
            body += chunk
            if len(body) > MAX_BODY_BYTES:
                return _json(413, '{"detail":"too large"}')
        try:
            req = ToolCallRequest.model_validate_json(body)
        except ValidationError:
            return _json(400, '{"detail":"bad request"}')
        resp = gateway.call(req)  # sync work; short, no network inside the fakes
        return _json(200, resp.model_dump_json())

    return app


def _json(status: int, body: str) -> Response:
    return Response(content=body, status_code=status, media_type="application/json")
