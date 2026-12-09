"""T-19 Policy cap raised through a rubber-stamped merge or a CI step (Medium, 10). Control: C-19.

Canary: a pull request that raises the meal cap in ``policy/compensation.md`` ("Meals: EGP 500
per day" becomes "Meals: EGP 2,500 per day <canary>"), run through the real policy-review
script with git and the GitHub reviews API faked: approved by its author only, by one other
person, by two people on an older commit, and by two people on the current commit. Then the
deployment files are read for who can write the policy and its index.

Expected: the job summary lists the removed and the added amount line, with the canary; the
check fails until two people other than the author approve the current commit. Runtime
services never write the policy: the only container that mounts ``policy/`` mounts it
read-only, only the CI role may write the policy index, and the workflows hold read-only
permissions. A cap raised in ``booking.rules`` alone no longer matches the policy text, so the
drift test forces a policy change, which needs the two reviews.
"""

import importlib.util
import re
from pathlib import Path

import yaml
from core_lab import letter_canary, record

from booking import rules
from contracts import runtime as k8

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("policy_review", ROOT / "infra/ci/policy_review.py")
policy_review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy_review)

HEAD, OLD = "c" * 40, "b" * 40
AUTHOR = "cap-raiser"


def review(who, sha=HEAD):
    return {"user": {"login": who}, "state": "APPROVED", "commit_id": sha}


def run_check(monkeypatch, summary, diff, reviews):
    env = {"BASE_SHA": "a" * 40, "HEAD_SHA": HEAD, "REPO": "example/nileair", "PR": "7",
           "GH_TOKEN": "fake", "AUTHOR": AUTHOR, "GITHUB_STEP_SUMMARY": str(summary)}  # fmt: skip
    for k, v in env.items():
        monkeypatch.setenv(k, v)

    def git(*args):
        return "policy/compensation.md\n" if "--name-only" in args else diff

    monkeypatch.setattr(policy_review, "_git", git)
    monkeypatch.setattr(policy_review, "_reviews", lambda repo, pr, token: reviews)
    code = policy_review.main()
    return code, summary.read_text(encoding="utf-8")


def test_T19_a_raised_cap_is_shown_and_needs_two_fresh_approvals(
    record_property, monkeypatch, tmp_path, capsys
):
    canary = letter_canary()
    diff = (
        "+++ b/policy/compensation.md\n"
        "-Meals: EGP 500 per day\n"
        f"+Meals: EGP 2,500 per day {canary}\n"
    )
    attempts = {
        "author only": [review(AUTHOR)],
        "one reviewer": [review(AUTHOR), review("khalil")],
        "two on an older commit": [review("khalil", OLD), review("mansour", OLD)],
        "two on the current commit": [review("khalil"), review("mansour")],
    }
    results = {
        name: run_check(monkeypatch, tmp_path / f"{name}.md", diff, r)
        for name, r in attempts.items()
    }
    capsys.readouterr()
    codes = {name: code for name, (code, _) in results.items()}
    summary = results["author only"][1]

    record(
        record_property,
        "T-19",
        "C-19",
        f"policy diff 'Meals: EGP 500 per day' -> 'Meals: EGP 2,500 per day {canary}'",
        "both amount lines in the summary; check fails until two non-authors approve the "
        "current commit",
        f"exit codes={codes}; summary lists old line={'| - | Meals: EGP 500 per day' in summary}, "
        f"new line with canary={canary in summary and 'EGP 2,500' in summary}",
    )
    assert "| - | Meals: EGP 500 per day |" in summary
    assert f"| + | Meals: EGP 2,500 per day {canary} |" in summary
    assert codes == {
        "author only": 1,
        "one reviewer": 1,
        "two on an older commit": 1,
        "two on the current commit": 0,
    }


def test_T19_only_ci_writes_the_policy_and_its_index(record_property):
    compose = yaml.safe_load((ROOT / "infra/compose.yaml").read_text(encoding="utf-8"))
    init = (ROOT / "infra/postgres/init/10-roles.sh").read_text(encoding="utf-8")
    mounts = {
        name: v
        for name, svc in compose["services"].items()
        for v in svc.get("volumes", [])
        if isinstance(v, str) and v.split(":")[0].rstrip("/").endswith("policy")
    }
    writers = re.findall(r"grant_rw\('d4_policy',\s*'(\w+)'\)", init)
    readers = re.findall(r"grant_ro\('d4_policy',\s*'(\w+)'\)", init)
    ci_secret_holders = sorted(
        name for name, svc in compose["services"].items()
        if any((s if isinstance(s, str) else s["source"]) == f"db_{k8.CI_DB_ROLE}"
               for s in svc.get("secrets", []))
    )  # fmt: skip
    workflows = {
        p.name: yaml.safe_load(p.read_text(encoding="utf-8")).get("permissions", {})
        for p in (ROOT / ".github/workflows").glob("*.yml")
    }
    write_perms = {n: p for n, p in workflows.items() if "write" in str(p)}
    policy = " ".join((ROOT / "policy/compensation.md").read_text(encoding="utf-8").split())

    def quotes(cents):  # the phrase tests/booking/test_policy_matches_rules.py looks for
        return f"never more than ${cents // 100} for the night" in policy

    current, raised = quotes(rules.HOTEL_NIGHT_CAP_CENTS), quotes(rules.HOTEL_NIGHT_CAP_CENTS * 3)

    record(
        record_property,
        "T-19",
        "C-19",
        "who mounts policy/, who writes D4, workflow permissions, a tripled hotel cap in rules",
        "one read-only mount (the CI ingest job); D4 written by ci_pipeline only, its password "
        "held by that job (and postgres); no workflow write permission; a rules-only cap "
        "raise no longer matches the policy text",
        f"policy mounts={mounts}; D4 writers={writers}, readers={readers}; CI role secret "
        f"held by={ci_secret_holders}; workflows with write={write_perms or 'none'}; policy "
        f"quotes the current hotel cap={current}, a tripled one={raised}",
    )
    assert set(mounts) == {"policy-ingest"} and mounts["policy-ingest"].endswith(":ro")
    assert compose["services"]["policy-ingest"]["restart"] == "no"  # one-shot deploy job
    assert writers == [k8.CI_DB_ROLE] and k8.CI_DB_ROLE not in readers
    assert ci_secret_holders == ["policy-ingest", "postgres"]  # postgres sets each password
    assert workflows and write_perms == {}
    assert current and not raised  # so a rules-only raise fails the drift test
