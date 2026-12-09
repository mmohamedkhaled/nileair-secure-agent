"""License report from the Python SBOM (M1 Section 10: "the SBOM license report in CI will
confirm each one"). Owner: Rinal.

    python -m supplychain.licenses build/bom/sbom.cdx.json build/bom/sbom-embeddings.cdx.json

One report per SBOM: the runtime environment (every service image) and the embeddings
environment (the images with torch, RG-33).

The repository is MIT and public. A strong-copyleft licence (GPL, AGPL) in a runtime
dependency fails the check; LGPL is allowed (we run it unmodified and distribute nothing:
M1's psycopg note) but listed; an unknown licence is listed for a human to check.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

_STRONG = re.compile(r"\b(A?GPL|GNU (Affero )?General Public)", re.I)
_WEAK = re.compile(r"\b(LGPL|GNU Lesser)", re.I)


def licences_of(component: dict) -> list[str]:
    out = []
    for entry in component.get("licenses", []):
        if "expression" in entry:
            out.append(entry["expression"])
        lic = entry.get("license", {})
        if lic.get("id") or lic.get("name"):
            out.append(lic.get("id") or lic.get("name"))
    return out


def classify(names: list[str]) -> str:
    text = " ".join(names)
    if not names:
        return "unknown"
    if _WEAK.search(text):
        return "weak-copyleft"
    if _STRONG.search(text):
        return "strong-copyleft"
    return "permissive"


def report(sbom: dict, title: str = "SBOM") -> tuple[str, list[str]]:
    rows, blocked = [], []
    for c in sorted(sbom.get("components", []), key=lambda c: c.get("name", "").lower()):
        names = licences_of(c)
        kind = classify(names)
        rows.append(
            f"| {c.get('name')} | {c.get('version', '')} | {', '.join(names) or '?'} | {kind} |"
        )
        if kind == "strong-copyleft":
            blocked.append(c.get("name", "?"))
    head = [
        f"### License report ({title})",
        "",
        "| Package | Version | Licence | Class |",
        "|---|---|---|---|",
    ]
    return "\n".join(head + rows) + "\n", blocked


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    blocked = []
    for path in map(Path, args):
        text, found = report(json.loads(path.read_text(encoding="utf-8")), path.name)
        blocked += [f"{name} ({path.name})" for name in found]
        print(text)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a", encoding="utf-8") as f:
                f.write(text)
    if blocked:
        print(f"::error::strong-copyleft licence in runtime dependencies: {', '.join(blocked)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
