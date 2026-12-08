"""AI-BOM, image BOM and license report."""

from pathlib import Path

import pytest

from llm_client.interface import ProviderError
from mcp_flights.server import manifest_hash
from supplychain import bom, licenses
from supplychain.models import EMBEDDER

REPO = Path(__file__).resolve().parents[2]
DIGEST = "sha256:" + "b" * 64


def _by_ref(doc):
    return {c["bom-ref"]: c for c in doc["components"]}


def test_ai_bom_lists_models_mcp_server_and_the_api():
    doc = bom.ai_bom(REPO)
    comps = _by_ref(doc)
    model = comps[f"model:{EMBEDDER.repo_id}"]
    assert model["version"] == EMBEDDER.revision
    assert model["hashes"] == [{"alg": "SHA-256", "content": EMBEDDER.sha256}]
    # The models .env.example pins (M1 R7: switched from Claude to GLM on 7 Dec 2026)
    assert {c["name"] for c in doc["components"]} >= {"glm-5.4", "glm-5.3-flash"}
    agent = comps["model:zai/agent"]
    assert agent["supplier"] == {"name": "Z.AI", "url": ["https://z.ai"]}
    agent_props = {p["name"]: p["value"] for p in agent["properties"]}
    assert agent_props["nileair:provider"] == "Z.AI, named by NILEAIR_LLM_PROVIDER"
    mcp = comps["mcp:nileair-flight-inventory"]
    props = {p["name"]: p["value"] for p in mcp["properties"]}
    assert props["nileair:mcp:tool-manifest-sha256"] == manifest_hash()
    # The service is whichever provider .env.example names, at the base URL settings.py fixes
    assert doc["services"][0]["endpoints"] == ["https://api.z.ai/api/anthropic/v1/messages"]
    assert doc["specVersion"] == "1.6"


def test_ai_bom_follows_the_provider_named_in_env_example(tmp_path):
    (tmp_path / ".env.example").write_text(
        "NILEAIR_LLM_PROVIDER=anthropic\n"
        "NILEAIR_AGENT_MODEL=claude-sonnet-5-5\n"
        "NILEAIR_EXTRACTOR_MODEL=claude-haiku-5-5\n"
    )
    doc = bom.ai_bom(tmp_path)
    names = {c["bom-ref"]: c["name"] for c in doc["components"]}
    assert names["model:anthropic/agent"] == "claude-sonnet-5-5"
    assert names["model:anthropic/extractor"] == "claude-haiku-5-5"
    assert doc["services"][0]["endpoints"] == ["https://api.anthropic.com/v1/messages"]


def test_ai_bom_refuses_a_provider_it_does_not_know(tmp_path):
    (tmp_path / ".env.example").write_text("NILEAIR_LLM_PROVIDER=somewhere-else\n")
    with pytest.raises(ProviderError, match="NILEAIR_LLM_PROVIDER must be one of"):
        bom.ai_bom(tmp_path)


def test_datasets_are_hashed_and_readmes_skipped(tmp_path):
    (tmp_path / "policy").mkdir()
    (tmp_path / "policy" / "README.md").write_text("x")
    (tmp_path / "policy" / "hotels.md").write_text("cap $140")
    found = bom.datasets(tmp_path)
    assert [c["name"] for c in found] == ["policy/hotels.md"]
    assert len(found[0]["hashes"][0]["content"]) == 64


def test_image_bom_reads_digests_from_compose_and_dockerfiles(tmp_path):
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra" / "compose.yaml").write_text(
        f"services:\n  db:\n    image: pgvector/pgvector:0.8.1-pg16@{DIGEST}\n"
    )
    (tmp_path / "infra" / "Dockerfile.service").write_text(
        f"ARG BASE=python:3.12-slim@{DIGEST}\nFROM ${{BASE}}\n"
    )
    names = {(c["name"], c["version"]) for c in bom.image_bom(tmp_path)["components"]}
    assert names == {("pgvector/pgvector", "0.8.1-pg16"), ("python", "3.12-slim")}


def test_license_classes():
    assert licenses.classify(["MIT"]) == "permissive"
    assert licenses.classify(["LGPL-3.0-only"]) == "weak-copyleft"
    assert licenses.classify(["AGPL-3.0"]) == "strong-copyleft"
    assert licenses.classify([]) == "unknown"
    sbom = {"components": [{"name": "pymupdf", "licenses": [{"license": {"id": "AGPL-3.0"}}]}]}
    _, blocked = licenses.report(sbom)
    assert blocked == ["pymupdf"]
