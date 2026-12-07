from fastapi.testclient import TestClient
from gateway_lab import GatewayLab

from gateway.app import MAX_BODY_BYTES, create_app


def client(lab):
    return TestClient(create_app(lab.gw))


def body(lab, tool="get_booking", args=None, token=None):
    return {"token": token or lab.token(), "tool": tool, "args": args or {}, "turn_id": "t1"}


def test_allowed_call_returns_result_and_audit_id():
    lab = GatewayLab()
    r = client(lab).post("/v1/tool-calls", json=body(lab))
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["audit_id"]


def test_denied_call_is_200_with_a_fixed_reason_and_audited():
    lab = GatewayLab()
    r = client(lab).post("/v1/tool-calls", json=body(lab, token="garbage"))  # noqa: S106
    assert r.status_code == 200 and r.json()["status"] == "denied"
    assert r.json()["reason"] == "invalid token" and "garbage" not in r.text
    assert lab.audit.events()[-1].audit_id == r.json()["audit_id"]


def test_malformed_and_unknown_tool_get_a_fixed_400_without_details():
    lab = GatewayLab()
    c = client(lab)
    for bad in ('{"nope":1}', "not json", '{"token":"x","tool":"drop_db","args":{},"turn_id":"t"}'):
        r = c.post("/v1/tool-calls", content=bad)
        assert (r.status_code, r.text) == (400, '{"detail":"bad request"}')


def test_oversized_body_is_refused_before_parsing():
    lab = GatewayLab()
    r = client(lab).post("/v1/tool-calls", content=b"x" * (MAX_BODY_BYTES + 1))
    assert r.status_code == 413 and lab.audit.events() == ()


def test_no_docs_or_other_routes():
    c = client(GatewayLab())
    assert c.get("/docs").status_code == 404 and c.get("/v1/tool-calls").status_code == 405
