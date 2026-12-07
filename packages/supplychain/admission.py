"""Admission rule for new dependencies (C-27; T-23 slopsquatting, T-20 typosquatting).

    python -m supplychain.admission --base origin/main     # CI, on a pull request

The rule from M1: a new dependency must exist, be the intended package and have a credible
maintainer history, and the lockfile diff is reviewed. This module automates the parts a
machine can check, for **every** package the PR adds to ``uv.lock`` (transitive ones too):

- REFUSE  the name does not exist on PyPI: a hallucinated name an attacker may register
          later (slopsquatting, T-23);
- REFUSE  the name is one or two edits from a well-known package and the project is young,
          has few releases or names no source repository (typosquatting, T-20);
- REVIEW  first released under 90 days ago, fewer than 3 releases, or no source repository;
- OK      otherwise.

A human still decides: the reviewer reads the report, confirms it is the intended package
and records the check beside the dependency in ``pyproject.toml`` (see the PR template).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # noqa: S404 - fixed git argv, no shell
import sys
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum

YOUNG = timedelta(days=90)
FEW_RELEASES = 3

# Names attackers imitate, plus everything our own stack uses. The base lockfile's names
# are added at run time.
WELL_KNOWN = frozenset(
    {
        "anthropic", "openai", "requests", "urllib3", "httpx", "httpcore", "aiohttp",
        "numpy", "pandas", "scipy", "scikit-learn", "torch", "tensorflow", "transformers",
        "tokenizers", "safetensors", "huggingface-hub", "sentence-transformers",
        "pydantic", "pydantic-core", "fastapi", "starlette", "uvicorn", "jinja2",
        "markupsafe", "python-multipart", "multipart", "cryptography", "pyjwt", "pyyaml",
        "setuptools", "pip", "wheel", "packaging", "certifi", "idna", "charset-normalizer",
        "pillow", "pypdf", "pypdf2", "pypdfium2", "pdfplumber", "pdfminer-six", "pymupdf",
        "pytesseract", "faker", "psycopg", "psycopg2", "psycopg2-binary", "psycopg-binary",
        "pgvector", "sqlalchemy", "redis", "celery", "boto3", "botocore", "click", "rich",
        "pytest", "ruff", "black", "mypy", "colorama", "python-dateutil", "six", "attrs",
        "typing-extensions", "beautifulsoup4", "lxml", "opentelemetry-api", "mcp",
    }
)  # fmt: skip


class Level(StrEnum):
    OK = "ok"
    REVIEW = "review"
    REFUSE = "refuse"


@dataclass(frozen=True)
class PackageInfo:
    name: str
    first_release: datetime | None
    releases: int
    source_url: str | None
    authors: str


@dataclass
class Verdict:
    name: str
    version: str
    level: Level = Level.OK
    reasons: list[str] = field(default_factory=list)
    info: PackageInfo | None = None

    def flag(self, level: Level, reason: str) -> None:
        self.reasons.append(reason)
        if list(Level).index(level) > list(Level).index(self.level):
            self.level = level


# lookup(name) -> PackageInfo, or None when PyPI has no such project.
Lookup = Callable[[str], PackageInfo | None]


def normalize(name: str) -> str:
    """PEP 503 name normalisation."""
    return re.sub(r"[-_.]+", "-", name).lower()


def lock_packages(lock_text: str) -> dict[str, str]:
    """name -> version for every registry package in a uv.lock."""
    data = tomllib.loads(lock_text) if lock_text.strip() else {}
    out = {}
    for pkg in data.get("package", []):
        source = pkg.get("source", {})
        if "registry" in source:  # skip our own project (editable / virtual)
            out[normalize(pkg["name"])] = pkg.get("version", "?")
    return out


def added(base: dict[str, str], head: dict[str, str]) -> dict[str, str]:
    return {n: v for n, v in sorted(head.items()) if n not in base}


def distance(a: str, b: str) -> int:
    """Damerau-Levenshtein distance (optimal string alignment)."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[len(a)][len(b)]


def lookalikes(name: str, known: Iterable[str]) -> list[str]:
    """Well-known names this one could be mistaken for (but is not)."""
    n = normalize(name)
    squashed = n.replace("-", "")
    out = []
    for k in known:
        if k == n:
            continue
        limit = 1 if len(k) <= 4 else 2
        if distance(n, k) <= limit or squashed == k.replace("-", ""):
            out.append(k)
    return sorted(out)


def assess(name: str, version: str, lookup: Lookup, known: Iterable[str], now: datetime) -> Verdict:
    v = Verdict(name, version)
    info = lookup(name)
    v.info = info
    if info is None:
        v.flag(Level.REFUSE, "does not exist on PyPI (possible hallucinated name, T-23)")
        return v
    young = info.first_release is None or now - info.first_release < YOUNG
    few = info.releases < FEW_RELEASES
    if young:
        v.flag(Level.REVIEW, "first released less than 90 days ago")
    if few:
        v.flag(Level.REVIEW, f"only {info.releases} release(s)")
    if not info.source_url:
        v.flag(Level.REVIEW, "names no source repository")
    near = lookalikes(name, known)
    if near:
        if young or few or not info.source_url:
            v.flag(Level.REFUSE, f"looks like {', '.join(near)} and is not established (T-20)")
        else:
            v.flag(Level.REVIEW, f"name is close to {', '.join(near)}: confirm it is intended")
    return v


def pypi_lookup(name: str, timeout: float = 10.0) -> PackageInfo | None:
    url = f"https://pypi.org/pypi/{normalize(name)}/json"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 - fixed https host
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    uploads = [
        datetime.fromisoformat(f["upload_time_iso_8601"].replace("Z", "+00:00"))
        for files in data.get("releases", {}).values()
        for f in files
        if f.get("upload_time_iso_8601")
    ]
    info = data.get("info", {})
    urls = {k.lower(): v for k, v in (info.get("project_urls") or {}).items()}
    source = next(
        (
            u
            for k, u in urls.items()
            if any(w in k for w in ("source", "repository", "code", "github", "homepage"))
            and any(h in u for h in ("github.com", "gitlab.com", "codeberg.org", "bitbucket"))
        ),
        None,
    )
    authors = ", ".join(
        x for x in (info.get("author"), info.get("author_email"), info.get("maintainer")) if x
    )
    return PackageInfo(
        name=info.get("name", name),
        first_release=min(uploads) if uploads else None,
        releases=sum(1 for files in data.get("releases", {}).values() if files),
        source_url=source,
        authors=authors[:200],
    )


def report(verdicts: list[Verdict]) -> str:
    if not verdicts:
        return "### Dependency admission (C-27)\n\nNo new packages in `uv.lock`.\n"
    lines = [
        "### Dependency admission (C-27)",
        "",
        "| Package | Version | Verdict | Why | Source | Authors |",
        "|---|---|---|---|---|---|",
    ]
    for v in verdicts:
        i = v.info
        lines.append(
            f"| `{v.name}` | {v.version} | **{v.level.value.upper()}** | "
            f"{'; '.join(v.reasons) or 'established project'} | "
            f"{(i.source_url if i else None) or '-'} | {(i.authors if i else '') or '-'} |"
        )
    lines += [
        "",
        "Reviewer: confirm each package is the one intended and record the check beside it "
        "in `pyproject.toml` (or `requirements/ci-tools.in`).",
    ]
    return "\n".join(lines) + "\n"


def _git_show(ref: str, path: str) -> str:
    argv = ["git", "show", f"{ref}:{path}"]  # git from PATH, as CI and developers run it
    proc = subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603
    return proc.stdout if proc.returncode == 0 else ""


def main(argv: list[str] | None = None, lookup: Lookup = pypi_lookup) -> int:
    parser = argparse.ArgumentParser(description="Admission check for new dependencies.")
    parser.add_argument("--base", required=True, help="git ref to compare against")
    parser.add_argument("--lock", default="uv.lock")
    args = parser.parse_args(argv)

    base = lock_packages(_git_show(args.base, args.lock))
    with open(args.lock, encoding="utf-8") as f:
        head = lock_packages(f.read())
    now = datetime.now(UTC)
    known = WELL_KNOWN | set(base)
    verdicts = [assess(n, ver, lookup, known, now) for n, ver in added(base, head).items()]
    text = report(verdicts)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text)
    refused = [v.name for v in verdicts if v.level is Level.REFUSE]
    if refused:
        print(f"::error::admission refused: {', '.join(refused)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
