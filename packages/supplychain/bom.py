"""AI-BOM and image BOM in CycloneDX 1.6 JSON (C-20). Owner: Rinal.

    python -m supplychain.bom --out build/bom     # writes aibom.cdx.json and images.cdx.json

The Python SBOM (every package, version, hash and licence) comes from cyclonedx-py in CI.
This module covers what a package SBOM cannot see:

- **AI-BOM** (``aibom.cdx.json``): the embedding model, pinned by commit and SHA-256 of
  every file; the two generation models, by pinned model ID, and the provider that serves
  them (both from ``.env.example``, M1 R7); the datasets the system is built on (policy
  corpus, seed data), each file by SHA-256; our MCP flight server, with the hash of the tool
  manifest the gateway pins (C-16); and the provider's API as an external service.
- **Image BOM** (``images.cdx.json``): every base image in our Dockerfiles and Compose
  file, by digest (the T-24 evidence M1 promised).

Everything is read from the repository, so the BOM changes when the code does.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess  # noqa: S404 - fixed git argv
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llm_client import settings
from supplychain.models import PINS

SPEC = "1.6"
_ENV_LINE = re.compile(r"^(NILEAIR_(?:AGENT|EXTRACTOR)_MODEL|NILEAIR_LLM_PROVIDER)=(\S+)$", re.M)
_IMAGE_REF = re.compile(
    r"^(?P<name>[^@\s]+?)(?::(?P<tag>[\w.-]+))?@(?P<digest>sha256:[0-9a-f]{64})$"
)
_DATASET_DIRS = ("policy", "seed")
_DATASET_SUFFIXES = {".md", ".json", ".csv", ".toml", ".pdf", ".png", ".jpg", ".jpeg", ".txt"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _doc(root: Path, name: str, components: list, services: list | None = None) -> dict:
    meta: dict[str, Any] = {
        "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tools": {"components": [{"type": "application", "name": "supplychain.bom"}]},
        "component": {
            "type": "application",
            "bom-ref": "nileair",
            "name": "nileair",
            "version": _git_rev(root),
            "description": name,
        },
    }
    doc = {
        "bomFormat": "CycloneDX",
        "specVersion": SPEC,
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": meta,
        "components": components,
    }
    if services:
        doc["services"] = services
    return doc


def _git_rev(root: Path) -> str:
    argv = ["git", "-C", str(root), "rev-parse", "HEAD"]
    proc = subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603
    return proc.stdout.strip() or "unknown"


def _prop(name: str, value: object) -> dict:
    return {"name": f"nileair:{name}", "value": str(value)}


def embedding_models() -> list[dict]:
    out = []
    for pin in PINS.values():
        out.append(
            {
                "type": "machine-learning-model",
                "bom-ref": f"model:{pin.repo_id}",
                "group": pin.repo_id.split("/")[0],
                "name": pin.repo_id.split("/")[1],
                "version": pin.revision,
                "purl": f"pkg:huggingface/{pin.repo_id}@{pin.revision}",
                "licenses": [{"license": {"id": pin.license}}],
                "hashes": [{"alg": "SHA-256", "content": pin.sha256}],
                "externalReferences": [
                    {"type": "distribution", "url": f"https://huggingface.co/{pin.repo_id}"}
                ],
                "modelCard": {
                    "modelParameters": {
                        "task": "sentence-similarity",
                        "architectureFamily": "BERT",
                    },
                    "considerations": {
                        "useCases": ["Embedding NileAir policy and partner chunks (4.5)"]
                    },
                },
                "properties": [
                    _prop("format", "safetensors only; pickle files refused at load (T-25)"),
                    _prop("loader", "supplychain.models.load_model"),
                    _prop("used-by", "svc-retrieval, ci-pipeline (policy ingest)"),
                    *[_prop(f"file-sha256:{f}", h) for f, h in sorted(pin.files.items())],
                ],
            }
        )
    return out


def _env_example(root: Path) -> dict[str, str]:
    env = root / ".env.example"
    return dict(_ENV_LINE.findall(env.read_text(encoding="utf-8"))) if env.exists() else {}


def generation_models(config: dict[str, str], provider: settings.Provider) -> list[dict]:
    roles = {
        "NILEAIR_AGENT_MODEL": ("agent", "svc-harness", "K2 tool schemas, one call per step"),
        "NILEAIR_EXTRACTOR_MODEL": ("extractor", "svc-intake", "none (C-4, dual-LLM)"),
    }
    out = []
    for var, (role, user, tools) in roles.items():
        model_id = config.get(var, "unset")
        out.append(
            {
                "type": "machine-learning-model",
                "bom-ref": f"model:{provider.id}/{role}",
                "supplier": {"name": provider.name, "url": [provider.url]},
                "group": provider.id,
                "name": model_id,
                "version": model_id,
                "description": (
                    f"{provider.model_family} {role} model, "
                    f"used through {provider.name}'s Messages API"
                ),
                "licenses": [{"license": {"name": provider.terms}}],
                "modelCard": {
                    "considerations": {
                        "useCases": [f"{role} ({user})"],
                    }
                },
                "properties": [
                    _prop("pinned-by", f"{var} (model ID in configuration, M1 R7)"),
                    _prop("provider", f"{provider.name}, named by NILEAIR_LLM_PROVIDER"),
                    _prop("hosting", "provider API; weights not distributed"),
                    _prop("tools", tools),
                    _prop("used-by", user),
                    _prop("settings", "docs/milestone-2/model-settings.md"),
                ],
            }
        )
    return out


def datasets(root: Path) -> list[dict]:
    out = []
    for d in _DATASET_DIRS:
        base = root / d
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in _DATASET_SUFFIXES:
                continue
            if p.name.lower() == "readme.md":
                continue
            rel = p.relative_to(root).as_posix()
            out.append(
                {
                    "type": "data",
                    "bom-ref": f"data:{rel}",
                    "name": rel,
                    "hashes": [{"alg": "SHA-256", "content": _sha256(p)}],
                    "data": [
                        {
                            "type": "dataset",
                            "name": rel,
                            "classification": "synthetic" if d == "seed" else "policy (trusted)",
                        }
                    ],
                    "properties": [_prop("trust", "trusted, two-reviewer merge (C-19)")]
                    if d == "policy"
                    else [_prop("trust", "synthetic, generated (SC-16)")],
                }
            )
    return out


def mcp_servers(root: Path) -> list[dict]:
    sys.path.insert(0, str(root / "services"))
    try:
        from mcp_flights.server import MANIFEST, manifest_hash
    except ImportError:
        return []
    finally:
        sys.path.pop(0)
    return [
        {
            "type": "application",
            "bom-ref": "mcp:nileair-flight-inventory",
            "name": "nileair-flight-inventory",
            "description": "Our MCP flight-inventory server (4.2); only the gateway may call it",
            "properties": [
                _prop("mcp:tools", ", ".join(sorted(MANIFEST))),
                _prop("mcp:tool-manifest-sha256", manifest_hash()),
                _prop("mcp:pinned-by", "gateway checks the manifest hash at start (C-16)"),
                _prop("source", "services/mcp_flights/server.py"),
            ],
        }
    ]


def external_services(provider: settings.Provider) -> list[dict]:
    return [
        {
            "bom-ref": f"service:{provider.id}-api",
            "provider": {"name": provider.name, "url": [provider.url]},
            "name": f"{provider.name} Messages API",
            "endpoints": [f"{provider.base_url}/v1/messages"],
            "authenticated": True,
            "x-trust-boundary": True,
            "data": [
                {"flow": "bi-directional", "classification": "PII-redacted case context (C-15)"}
            ],
            "properties": [
                _prop("selected-by", "NILEAIR_LLM_PROVIDER in .env.example (M1 R7)"),
                _prop("keys", "separate agent and extractor keys, each with a spend cap (C-14)"),
            ],
        }
    ]


def images(root: Path) -> list[dict]:
    refs: dict[str, set[str]] = {}
    files = [*root.glob("infra/**/Dockerfile*"), *root.glob("infra/**/compose*.yaml")]
    pattern = re.compile(
        r"(?:^\s*image:\s*|^\s*FROM\s+|^\s*ARG\s+\w+=)['\"]?(\S+@sha256:[0-9a-f]{64})"
    )
    for f in sorted(files):
        for line in f.read_text(encoding="utf-8").splitlines():
            if m := pattern.match(line):
                refs.setdefault(m.group(1), set()).add(f.relative_to(root).as_posix())
    out = []
    for ref, where in sorted(refs.items()):
        m = _IMAGE_REF.match(ref)
        if not m:
            continue
        out.append(
            {
                "type": "container",
                "bom-ref": f"image:{ref}",
                "name": m["name"],
                "version": m["tag"] or m["digest"],
                "hashes": [{"alg": "SHA-256", "content": m["digest"].split(":", 1)[1]}],
                "purl": f"pkg:docker/{m['name']}@{m['digest'].replace(':', '%3A')}",
                "properties": [_prop("referenced-in", ", ".join(sorted(where)))],
            }
        )
    return out


def ai_bom(root: Path) -> dict:
    config = _env_example(root)
    provider = settings.provider_named(
        config.get("NILEAIR_LLM_PROVIDER", settings.DEFAULT_PROVIDER)
    )
    comps = [
        *embedding_models(),
        *generation_models(config, provider),
        *datasets(root),
        *mcp_servers(root),
    ]
    return _doc(root, "NileAir AI bill of materials", comps, external_services(provider))


def image_bom(root: Path) -> dict:
    return _doc(root, "NileAir container base images", images(root))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the AI-BOM and the image BOM.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--out", default="build/bom")
    args = parser.parse_args(argv)
    root, out = Path(args.root).resolve(), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, doc in (("aibom.cdx.json", ai_bom(root)), ("images.cdx.json", image_bom(root))):
        (out / name).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {out / name}: {len(doc['components'])} components")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
