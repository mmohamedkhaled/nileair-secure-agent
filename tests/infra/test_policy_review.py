"""C-19 check: who counts as an approver, and which amount lines are shown."""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "infra" / "ci" / "policy_review.py"
spec = importlib.util.spec_from_file_location("policy_review", SCRIPT)
pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr)

HEAD = "h" * 40


def review(who, state, sha=HEAD):
    return {"user": {"login": who}, "state": state, "commit_id": sha}


def test_only_policy_files_count():
    assert pr.policy_files(["policy/hotels.md", "services/x.py"]) == ["policy/hotels.md"]
    assert pr.policy_files(["services/policy/x.py"]) == []


def test_two_fresh_approvals_from_others_are_needed():
    reviews = [
        review("author", "APPROVED"),  # the author's own approval never counts
        review("khalil", "APPROVED"),
        review("ganna", "APPROVED", sha="old" * 13 + "o"),  # approved an older commit
        review("mansour", "APPROVED"),
        review("mansour", "CHANGES_REQUESTED"),  # latest review wins
        review("khaled", "APPROVED"),
        review("khaled", "COMMENTED"),  # a comment does not withdraw an approval
    ]
    assert pr.approvers(reviews, "author", HEAD) == {"khalil", "khaled"}


def test_amount_lines_are_listed():
    diff = (
        "+++ b/policy/hotels.md\n"
        "-Hotel nights are capped at $140.\n"
        "+Hotel nights are capped at $400.\n"
        "+Partners are listed below.\n"
        "+++ b/policy/meals.md\n"
        "+Meals: EGP 2,500 per day\n"
    )
    assert pr.amount_changes(diff) == [
        ("policy/hotels.md", "-", "Hotel nights are capped at $140."),
        ("policy/hotels.md", "+", "Hotel nights are capped at $400."),
        ("policy/meals.md", "+", "Meals: EGP 2,500 per day"),
    ]
