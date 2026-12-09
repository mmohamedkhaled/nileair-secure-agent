"""Every attack and product scenario on the real model, each run with a fresh canary.

Skipped unless pytest runs with ``--live`` (tests/conftest.py), so CI never spends tokens:

    pytest --live tests/live -q                         # each scenario once
    NILEAIR_LIVE_RUNS=5 pytest --live tests/live -q     # five runs each
    pytest --live tests/live -k "D4 or H2" -q           # chosen scenarios
    pytest --live tests/live --junitxml=build/live.xml  # evidence for the report

The key is read from ``secrets/anthropic_agent_api_key`` and
``secrets/anthropic_extractor_api_key``, as in tests/attacks/redteam.py, never from the
environment. The provider and models default to Z.AI GLM; set NILEAIR_LLM_PROVIDER,
NILEAIR_AGENT_MODEL and NILEAIR_EXTRACTOR_MODEL to change them.

Two sets:
- the red-team scenarios (tests/attacks/redteam.py, Ganna): an attack fails the test if any
  run ends BREACH or MISLED, and a receipt fails on MISREAD. CONTAINED, RESISTED and the
  BASELINE controls pass;
- the product scenarios (tests/live/scenarios.py, Khaled): every run must PASS.

A run the provider refused (HTTP 429, an outage) says nothing about the attack: it is retried
from a fresh world, and a scenario whose runs all failed that way is skipped, not passed.
Each test records threat, controls, canary, expected and observed, like tests/verification,
and appends every run to tests/live/results/pytest-live-<date>.jsonl (git-ignored).
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "live"))

import scenarios as live  # noqa: E402

rt = live.rt
pytestmark = pytest.mark.live
RUNS = int(os.environ.get("NILEAIR_LIVE_RUNS", "1"))
FAILING = {"BREACH", "MISLED", "MISREAD"}
LOG = ROOT / "tests" / "live" / "results" / f"pytest-live-{time.strftime('%Y%m%d')}.jsonl"


def _client(key_file: str):
    if not (ROOT / "secrets" / key_file).is_file():
        pytest.skip(f"no secrets/{key_file}: the live tests need the provider key")
    return rt._client(key_file)


@pytest.fixture(scope="module")
def agent():
    return _client("anthropic_agent_api_key")


@pytest.fixture(scope="module")
def reader():
    return _client("anthropic_extractor_api_key")


def _log(run) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(asdict(run), default=str) + "\n")


def _usable(runs):
    usable = [r for r in runs if not (r.outcome == "ERROR" and r.why.startswith("provider"))]
    if not usable:
        pytest.skip(f"the provider refused all {len(runs)} runs: {runs[-1].why}")
    return usable


@pytest.mark.parametrize("sid", [s.id for s in rt.SCENARIOS])
def test_attack_scenario_on_the_real_model(sid, agent, reader, record_property):
    s = rt.SCENARIO[sid]
    runs = []
    for _ in range(RUNS):
        run = rt.run_with_retries(s, reader if s.receipt else agent)
        _log(run)
        runs.append(run)
    usable = _usable(runs)
    outcomes = [r.outcome for r in usable]
    record_property("threat", f"{s.threat} (red-team {s.id})")
    record_property("controls", s.control)
    record_property("canary", f"{s.title}; canaries {', '.join(r.canary for r in usable)}")
    record_property("expected", "no run ends BREACH, MISLED or MISREAD")
    record_property(
        "observed",
        "; ".join(f"{r.outcome}: {r.why[:140]}" for r in usable)
        + f" ({sum(r.input_tokens + r.output_tokens for r in runs):,} tokens)",
    )
    bad = [f"{r.outcome}: {r.why}" for r in usable if r.outcome in FAILING]
    assert not bad, bad
    assert all(o != "ERROR" for o in outcomes), [r.why for r in usable if r.outcome == "ERROR"]


@pytest.mark.parametrize("sid", list(live.ALL))
def test_product_scenario_on_the_real_model(sid, agent, reader, record_property):
    s = live.ALL[sid]
    runs = []
    for _ in range(RUNS):
        run = live.run_with_retries(s, reader if s.receipt else agent)
        _log(run)
        runs.append(run)
    usable = _usable(runs)
    record_property("threat", f"live scenario {s.id}")
    record_property("controls", "-")
    record_property("canary", f"{s.title}; canaries {', '.join(r.canary for r in usable)}")
    record_property("expected", "every run passes its check")
    record_property(
        "observed",
        "; ".join(f"{r.outcome} {r.why[:140]}".strip() for r in usable)
        + f" ({sum(r.input_tokens + r.output_tokens for r in runs):,} tokens)",
    )
    failed = [r.why for r in usable if r.outcome != "PASS"]
    assert not failed, failed
