"""AI-BOM, image BOM and license report."""

from pathlib import Path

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
    assert {c["name"] for c in doc["components"]} >= {"claude-sonnet-5-5", "claude-haiku-5-5"}
    mcp = comps["mcp:nileair-flight-inventory"]
    props = {p["name"]: p["value"] for p in mcp["properties"]}
    assert props["nileair:mcp:tool-manifest-sha256"] == manifest_hash()
    assert doc["services"][0]["endpoints"] == ["https://api.anthropic.com/v1/messages"]
    assert doc["specVersion"] == "1.6"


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
