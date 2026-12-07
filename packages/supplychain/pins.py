"""Pin check (C-20, T-24): every CI action by commit SHA, every image by digest.

    python -m supplychain.pins            # scans .github/, infra/ and every Dockerfile

A tag (``@v4``, ``:16``, ``:latest``) can be re-pointed upstream to code that reads CI
secrets or alters the image we ship. A full commit SHA or a ``sha256:`` digest cannot. The
check fails on any reference that has no immutable pin, including a reusable workflow, a
``docker://`` action, a Dockerfile ``FROM`` and a Compose ``image:``. A trailing comment
with the human-readable tag (``# v7.0.1``) is allowed and encouraged.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

_SHA = re.compile(r"^[0-9a-f]{40}$")
_DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
_USES = re.compile(r"^\s*(?:-\s*)?uses:\s*['\"]?([^'\"#\s]+)")
_IMAGE = re.compile(r"^\s*image:\s*['\"]?([^'\"#\s]+)")
_FROM = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", re.IGNORECASE)
_VAR = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?")
_ARG = re.compile(r"^\s*ARG\s+([A-Za-z_][A-Za-z0-9_]*)=(\S+)", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    ref: str
    why: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.ref}: {self.why}"


def check_action(ref: str) -> str | None:
    """None if ``ref`` (the value of a ``uses:`` key) is immutable, else the reason."""
    if ref.startswith("./"):
        return None  # an action in this repository, pinned by our own commit
    if ref.startswith("docker://"):
        return None if _DIGEST.search(ref) else "docker action without a sha256 digest"
    if "@" not in ref:
        return "action without any version"
    version = ref.rsplit("@", 1)[1]
    if not _SHA.match(version):
        return f"pinned to '{version}', a moving tag or branch; use the full commit SHA"
    return None


def check_image(ref: str) -> str | None:
    """None if an image reference is pinned by digest, else the reason."""
    if ref.lower() == "scratch":
        return None
    if not _DIGEST.search(ref):
        return "image without a sha256 digest"
    return None


def scan_workflow(path: Path, root: Path) -> list[Finding]:
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        m = _USES.match(line)
        if m and (why := check_action(m.group(1))):
            out.append(Finding(_rel(path, root), n, m.group(1), why))
        m = _IMAGE.match(line)
        if m and (why := check_image(m.group(1))):
            out.append(Finding(_rel(path, root), n, m.group(1), why))
    return out


def scan_compose(path: Path, root: Path) -> list[Finding]:
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        m = _IMAGE.match(line)
        if m and (why := check_image(m.group(1))):
            out.append(Finding(_rel(path, root), n, m.group(1), why))
    return out


def scan_dockerfile(path: Path, root: Path) -> list[Finding]:
    out, args, stages = [], {}, set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if m := _ARG.match(line):
            args[m.group(1)] = m.group(2).strip("'\"")
            continue
        m = _FROM.match(line)
        if not m:
            continue
        ref = re.sub(
            r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?", lambda a: args.get(a.group(1), ""), m.group(1)
        )
        parts = line.split()
        if len(parts) >= 4 and parts[-2].lower() == "as":
            stages.add(parts[-1].lower())
        if ref.lower() in stages:
            continue  # an earlier build stage in the same file
        if why := check_image(ref):
            out.append(Finding(_rel(path, root), n, m.group(1), why))
    return out


def scan_repo(root: Path) -> list[Finding]:
    root = Path(root)
    findings: list[Finding] = []
    gh = root / ".github"
    if gh.is_dir():
        for p in sorted([*gh.rglob("*.yml"), *gh.rglob("*.yaml")]):
            if "dependabot" not in p.name:
                findings += scan_workflow(p, root)
    for p in sorted(root.rglob("*")):
        if any(part in {".git", ".venv", "node_modules"} for part in p.parts):
            continue
        name = p.name.lower()
        if p.is_file() and (name == "dockerfile" or name.startswith("dockerfile.")
                            or name.endswith(".dockerfile")):  # fmt: skip
            findings += scan_dockerfile(p, root)
        elif p.is_file() and re.match(r"^(docker-)?compose(\.[\w-]+)?\.ya?ml$", name):
            findings += scan_compose(p, root)
    return findings


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]) if args else Path(".")
    findings = scan_repo(root)
    for f in findings:
        print(f"::error file={f.path},line={f.line}::{f.ref}: {f.why}")
    if findings:
        print(f"pin check FAILED: {len(findings)} unpinned reference(s)")
        return 1
    print("pin check OK: every action is pinned to a commit SHA and every image to a digest")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
