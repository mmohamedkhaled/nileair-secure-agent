"""Every model setting, in one place. Owner: Khaled.

docs/milestone-2/model-settings.md explains each value and lists the API features we
deliberately don't use. Change the two together.

Model IDs and the provider are configuration, not code (K8): the IDs come from
NILEAIR_AGENT_MODEL and NILEAIR_EXTRACTOR_MODEL, the provider from NILEAIR_LLM_PROVIDER
(see PROVIDERS). The values below were checked for claude-sonnet-5-5 and glm-5.4 (agent) and
claude-haiku-5-5 and glm-5.3-flash (extractor); re-check them before switching (M1, R7).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from contracts.runtime import Env
from llm_client.interface import ProviderError

# --- Agent: the harness's planner-executor loop (process 3.2) ----------------------
AGENT_MAX_TOKENS = 1024  # output tokens per step (M1, R1)
AGENT_THINKING = "between_tools"  # thinking off; Sonnet 5.5's lowest thinking setting
AGENT_EFFORT = "medium"  # between_tools accepts "high" or below

# --- Extractor: tool-less, one JSON schema (C-4) ----------------------------------------
EXTRACTOR_MAX_TOKENS = 1024
EXTRACTOR_THINKING = "disabled"  # Haiku 5.5 accepts this at effort "high" or below
EXTRACTOR_EFFORT = "low"
# Sent only to a provider with enforces_json_schema False. It accepts `format` but does not
# apply it, so the schema is put in the prompt and the reply is parsed by
# parse_json_object_unenforced. The schema follows this text as compact JSON.
JSON_INSTRUCTION = (
    "Reply with one JSON object and nothing else, no prose and no Markdown. "
    "It must conform to this JSON Schema: "
)

# --- Both ----------------------------------------------------------------------------
# No temperature/top_p/top_k: API version 2026-10-21 rejects them on every model.
REQUEST_TIMEOUT_SECONDS = 30.0
MAX_RETRIES = 0  # T-37: an outage goes to a human, never into a retry loop

# --- Provider: who serves the Messages API (M1, R7) ------------------------------------
# Both providers speak Anthropic's Messages API, so one client serves both. Base URLs are
# fixed here and never read from the environment: left to itself the SDK also follows
# ANTHROPIC_BASE_URL, and a stray value would send the API key and passenger text to another
# host. NILEAIR_LLM_PROVIDER must name one of PROVIDERS; anything else refuses to start.
DEFAULT_PROVIDER = "anthropic"


@dataclass(frozen=True)
class Provider:
    id: str  # the value NILEAIR_LLM_PROVIDER holds
    name: str  # the company, for the AI-BOM
    url: str  # its public site, for the AI-BOM
    base_url: str  # the Messages API, without the trailing slash the SDK adds
    model_family: str  # what the provider calls its models
    terms: str  # the licence the API is offered under, for the AI-BOM
    # Whether output_config.format json_schema binds the reply. False means the extractor's
    # JSON is asked for in the prompt and checked in code instead (C-4).
    enforces_json_schema: bool


PROVIDERS: dict[str, Provider] = {
    "anthropic": Provider(
        id="anthropic",
        name="Anthropic",
        url="https://www.anthropic.com",
        base_url="https://api.anthropic.com",
        model_family="Claude",
        terms="Anthropic commercial terms",
        enforces_json_schema=True,
    ),
    "zai": Provider(
        id="zai",
        name="Z.AI",
        url="https://z.ai",
        base_url="https://api.z.ai/api/anthropic",  # Z.AI's Anthropic-compatible endpoint
        model_family="GLM",
        terms="Z.AI API terms (docs.z.ai/legal-agreement)",
        enforces_json_schema=False,
    ),
}


def provider() -> Provider:
    """The provider NILEAIR_LLM_PROVIDER names; Anthropic when the variable is unset."""
    name = os.environ.get(Env.LLM_PROVIDER, DEFAULT_PROVIDER).strip().lower() or DEFAULT_PROVIDER
    return provider_named(name)


def provider_named(name: str) -> Provider:
    if name not in PROVIDERS:
        raise ProviderError(f"{Env.LLM_PROVIDER} must be one of: {', '.join(sorted(PROVIDERS))}")
    return PROVIDERS[name]


def agent_model() -> str:
    return _required_env(Env.AGENT_MODEL)


def extractor_model() -> str:
    return _required_env(Env.EXTRACTOR_MODEL)


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ProviderError(f"{name} is not set")
    return value
