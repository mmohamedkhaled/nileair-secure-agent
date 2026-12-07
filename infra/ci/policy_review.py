"""Policy changes need two named reviewers and show every changed amount (C-19, T-19).

Run by .github/workflows/policy-review.yml on every pull request and every review. Branch
protection makes its check required, so a PR touching ``policy/`` cannot merge until two
people other than its author have approved the current version; a PR that does not touch
``policy/`` passes at once. GitHub cannot require two reviewers for one folder only, which
is why this check exists. The job summary lists every dollar amount added or removed, so
reviewers see "hotel cap $140 -> $400" without reading the whole diff.
"""

from __future__ import annotations

import json
import os
import re
import subprocess  # noqa: S404 - fixed git argv
import sys
import urllib.request

REQUIRED_APPROVALS = 2
POLICY_DIRS = ("policy/",)
_AMOUNT = re.compile(r"(?:\$|USD\s?|EGP\s?|EUR\s?)\d[\d,]*(?:\.\d+)?")


def policy_files(changed: list[str]) -> list[str]:
    return [f for f in changed if f.startswith(POLICY_DIRS)]


def approvers(reviews: list[dict], author: str, head_sha: str) -> set[str]:
    """Reviewers whose latest review is an approval of the current head commit."""
    latest: dict[str, dict] = {}
    for r in reviews:  # the API returns reviews in chronological order
        who = (r.get("user") or {}).get("login")
        if not who or who == author or r.get("state") == "COMMENTED":
            continue
        latest[who] = r
    return {
        who for who, r in latest.items()
        if r.get("state") == "APPROVED" and r.get("commit_id") == head_sha
    }  # fmt: skip


def amount_changes(diff: str) -> list[tuple[str, str, str]]:
    """(file, '-' or '+', line) for each changed line that mentions an amount."""
    out, current = [], ""
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line[:1] in "+-" and not line.startswith(("+++", "---")) and _AMOUNT.search(line):
            out.append((current, line[0], line[1:].strip()[:200]))
    return out


def _git(*args: str) -> str:
    argv = ["git", *args]
    return subprocess.run(argv, capture_output=True, text=True, check=True).stdout  # noqa: S603


def _reviews(repo: str, pr: str, token: str) -> list[dict]:
    url = f"https://api.github.com/repos/{repo}/pulls/{pr}/reviews?per_page=100"
    req = urllib.request.Request(  # noqa: S310 - fixed https host
        url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    )
    with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310
        return json.load(r)


def main() -> int:
    base, head = os.environ["BASE_SHA"], os.environ["HEAD_SHA"]
    changed = _git("diff", "--name-only", f"{base}...{head}").split()
    touched = policy_files(changed)
    lines = ["### Policy review (C-19)", ""]
    if not touched:
        lines.append("No file under `policy/` changed: nothing to check.")
        _summary(lines)
        return 0
    got = approvers(
        _reviews(os.environ["REPO"], os.environ["PR"], os.environ["GH_TOKEN"]),
        os.environ["AUTHOR"],
        head,
    )
    lines += [f"Policy files changed: {', '.join(f'`{f}`' for f in touched)}", ""]
    changes = amount_changes(_git("diff", "-U0", f"{base}...{head}", "--", *POLICY_DIRS))
    if changes:
        lines += ["| File | | Line with an amount |", "|---|---|---|"]
        lines += [f"| `{f}` | {sign} | {text.replace('|', '/')} |" for f, sign, text in changes]
    else:
        lines.append("No dollar, EGP or EUR amount changed.")
    lines += ["", f"Approvals of the current commit: {len(got)} of {REQUIRED_APPROVALS} "
              f"({', '.join(sorted(got)) or 'none'})."]  # fmt: skip
    _summary(lines)
    if len(got) < REQUIRED_APPROVALS:
        print(f"::error::policy/ changed: needs {REQUIRED_APPROVALS} approvals from people "
              f"other than the author on the latest commit; has {len(got)}")  # fmt: skip
        return 1
    return 0


def _summary(lines: list[str]) -> None:
    text = "\n".join(lines) + "\n"
    print(text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


if __name__ == "__main__":
    sys.exit(main())
