"""Print the verification evidence from pytest's JUnit XML as a Markdown table (RQ-21).

    pytest --junitxml=build/junit.xml && python infra/ci/junit_summary.py build/junit.xml

Every test in tests/verification records threat, canary, controls, expected and observed
with ``record_property``. CI appends this table to the job summary, so the evidence for
each Critical and High threat is visible on every run (report section 3).
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET  # noqa: S405 - our own pytest output, not untrusted XML

FIELDS = ("threat", "controls", "canary", "expected", "observed")


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")[:300]


def main(path: str) -> int:
    root = ET.parse(path).getroot()  # noqa: S314
    rows = []
    for case in root.iter("testcase"):
        props = {p.get("name"): p.get("value", "") for p in case.iter("property")}
        if "threat" not in props:
            continue
        if case.find("failure") is not None or case.find("error") is not None:
            result = "FAIL"
        elif case.find("skipped") is not None:
            result = "skipped"
        else:
            result = "pass"
        rows.append((props["threat"], result, *(props.get(f, "") for f in FIELDS[1:])))
    rows.sort(key=lambda r: int("".join(c for c in r[0] if c.isdigit()) or 0))
    print("### Verification evidence (tests/verification)\n")
    print("| Threat | Result | Controls | Canary | Expected | Observed |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(cell(x) for x in r) + " |")
    print(f"\n{len(rows)} threat tests; {sum(r[1] == 'pass' for r in rows)} passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
