"""One evidence format for every boundary test, so CI's table and the report can read it.

``record`` writes the same five fields as the threat tests in tests/verification (threat,
controls, canary, expected, observed) and puts the boundary first in ``threat``:
"TB-8 / T-2, T-9". The coverage guard (test_coverage_guard.py) reads the ``record`` calls in
this folder to see which boundaries and threats are tested, so the first three arguments
after ``record_property`` must be plain string or list literals.
"""

import secrets
import string


def letter_canary() -> str:
    """Letters only: a hex canary can hold a digit run that redaction rightly removes."""
    return "CANARY-" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(8))


def record(record_property, boundary, threats, controls, canary, expected, observed):
    label = f"{boundary} / {', '.join(threats)}" if threats else boundary
    for name, value in (
        ("threat", label),
        ("controls", controls),
        ("canary", canary),
        ("expected", expected),
        ("observed", observed),
    ):
        record_property(name, value)
