"""Shared setup for the trust-boundary tests (Khaled).

One test file per area, one test per boundary crossing in the M1 diagrams (TB-1 to TB-21).
Each test sends a harmless canary across the boundary and records what was delivered and what
was refused, with ``record`` (see evidence.py), so the JUnit XML holds the evidence.

The labs of ``tests/verification`` are reused as they are: the real web app, gateway, booking
core and notifier on fakes for the stores and the model. All data is synthetic.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TESTS / "verification"), str(TESTS / "boundaries")]


def _load_verification_conftest():
    spec = importlib.util.spec_from_file_location(
        "verification_conftest", TESTS / "verification" / "conftest.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VC = _load_verification_conftest()


@pytest.fixture
def lab():
    """The whole web app on fakes, with a controllable clock and separate browsers."""
    return VC.Lab()


@pytest.fixture
def keys():
    return VC.k1.generate_keypair()
