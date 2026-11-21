"""Every model setting, in one place. Owner: Khaled.

docs/milestone-2/model-settings.md explains each value and lists the API features we
deliberately don't use. Change the two together.

Model IDs are configuration, not code (K8): they come from NILEAIR_AGENT_MODEL and
NILEAIR_EXTRACTOR_MODEL. The values below were checked for claude-sonnet-5-5 (agent) and
claude-haiku-5-5 (extractor); re-check them before switching models (M1, R7).
"""

from __future__ import annotations

import os

from contracts.runtime import Env
from llm_client.interface import ProviderError

# --- Agent: the harness's planner-executor loop (process 3.2) ----------------------
AGENT_MAX_TOKENS = 1024  # output tokens per step (M1, R1)
AGENT_THINKING = "between_tools"  # thinking off; Sonnet 5.5's lowest thinking setting
AGENT_EFFORT = "medium"  # between_tools accepts "high" or below

# --- Extractor: tool-less, one forced JSON schema (C-4) ------------------------------
EXTRACTOR_MAX_TOKENS = 1024
EXTRACTOR_THINKING = "disabled"  # Haiku 5.5 accepts this at effort "high" or below
EXTRACTOR_EFFORT = "low"

# --- Both ----------------------------------------------------------------------------
# No temperature/top_p/top_k: API version 2026-10-21 rejects them on every model.
REQUEST_TIMEOUT_SECONDS = 30.0
MAX_RETRIES = 0  # T-37: an outage goes to a human, never into a retry loop


def agent_model() -> str:
    return _required_env(Env.AGENT_MODEL)


def extractor_model() -> str:
    return _required_env(Env.EXTRACTOR_MODEL)


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ProviderError(f"{name} is not set")
    return value
