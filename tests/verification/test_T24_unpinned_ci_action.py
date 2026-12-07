"""T-24 Unpinned CI action or base image re-pointed upstream (High, 15). Control: C-20.

Canary: a workflow that uses an action by tag (``actions/checkout@v4``) and a Compose file
with an image by tag. Expected: the pin check CI runs fails on both. Also checks that this
repository's own workflows, Dockerfiles and Compose file pass the same check.
"""

from pathlib import Path

from supplychain import pins

REPO = Path(__file__).resolve().parents[2]


def test_T24_tag_references_fail_the_pin_check(tmp_path, record_property):
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "canary.yml").write_text("jobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n")
    (tmp_path / "compose.yaml").write_text("services:\n  db:\n    image: postgres:16\n")
    canary = pins.main([str(tmp_path)])
    ours = pins.scan_repo(REPO)

    record_property("threat", "T-24")
    record_property("canary", "uses: actions/checkout@v4; image: postgres:16")
    record_property("controls", "C-20")
    record_property("expected", "pin check fails on the canary and passes on this repository")
    record_property("observed", f"canary exit={canary}; unpinned refs in repo={len(ours)}")
    assert canary == 1
    assert ours == [], "\n".join(map(str, ours))
