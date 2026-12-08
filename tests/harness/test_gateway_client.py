"""The harness's HTTP client for svc-gateway (K2 over POST /v1/tool-calls)."""

import urllib.parse

from fastapi.testclient import TestClient

from contracts.token import ToolName
from contracts.tool_calls import DenyReason, ToolCallRequest, ToolCallResponse, ToolCallStatus
from harness.gateway_client import HttpGateway

REQ = ToolCallRequest(token="t" * 40, tool=ToolName.GET_BOOKING, args={}, turn_id="turn-1")


def via(test_client):
    def send(request, timeout):
        path = urllib.parse.urlsplit(request.full_url).path
        r = test_client.request(request.get_method(), path, content=request.data,
                                headers=dict(request.header_items()))  # fmt: skip
        return r.status_code, r.content

    return send


def test_a_call_reaches_the_gateway_app_and_comes_back():
    from fastapi import FastAPI, Request
    from fastapi.responses import Response

    seen = []
    app = FastAPI()

    @app.post("/v1/tool-calls")
    async def tool_calls(request: Request) -> Response:
        seen.append(ToolCallRequest.model_validate_json(await request.body()))
        ok = ToolCallResponse(status=ToolCallStatus.OK, result={"pnr": "LAY417"}, audit_id="a1")
        return Response(ok.model_dump_json(), media_type="application/json")

    out = HttpGateway("http://svc-gateway:8000", send=via(TestClient(app))).call(REQ)
    assert seen == [REQ] and out.status is ToolCallStatus.OK and out.result == {"pnr": "LAY417"}


def test_an_unreachable_or_confused_gateway_is_a_tool_error():
    """The harness counts tool errors and hands off after three (C-14); it never crashes."""
    for send in (
        lambda r, t: (_ for _ in ()).throw(OSError("refused")),
        lambda r, t: (503, b""),
        lambda r, t: (200, b"not json"),
    ):
        out = HttpGateway("http://svc-gateway:8000", send=send).call(REQ)
        assert out.status is ToolCallStatus.ERROR and out.reason == DenyReason.INTERNAL_ERROR
