"""The licence gate over the SBOMs (M1 Section 10, C-20): strong copyleft fails CI."""

import json

from supplychain import licenses


def _sbom(*components):
    return {"components": [{"name": n, "version": "1", "licenses": [{"license": {"id": lic}}]}
                           for n, lic in components]}  # fmt: skip


def test_classes():
    assert licenses.classify(["MIT"]) == "permissive"
    assert licenses.classify(["LGPL-3.0-only"]) == "weak-copyleft"
    assert licenses.classify(["AGPL-3.0"]) == "strong-copyleft"
    assert licenses.classify([]) == "unknown"


def test_every_sbom_is_reported_by_name_and_any_gpl_fails(tmp_path, capsys):
    runtime, embeddings = tmp_path / "sbom.cdx.json", tmp_path / "sbom-embeddings.cdx.json"
    runtime.write_text(json.dumps(_sbom(("fastapi", "MIT"), ("psycopg", "LGPL-3.0-only"))))
    embeddings.write_text(json.dumps(_sbom(("torch", "BSD-3-Clause"))))
    assert licenses.main([str(runtime), str(embeddings)]) == 0
    out = capsys.readouterr().out
    assert "License report (sbom.cdx.json)" in out
    assert "License report (sbom-embeddings.cdx.json)" in out

    embeddings.write_text(json.dumps(_sbom(("torch", "BSD-3-Clause"), ("pymupdf", "AGPL-3.0"))))
    assert licenses.main([str(runtime), str(embeddings)]) == 1
    assert "pymupdf (sbom-embeddings.cdx.json)" in capsys.readouterr().out
