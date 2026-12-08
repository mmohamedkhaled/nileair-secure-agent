"""Which LLM client a service builds, from its settings. Owner: Khaled; 8 Dec 2026.

``NILEAIR_LLM_PROVIDER`` names one of ``settings.PROVIDERS`` (``anthropic``, the default, or
``zai``), both served by AnthropicClient over the Messages API, or ``ollama``, which only
the test-only ``infra/compose.e2e.yaml`` sets, for the end-to-end run with a local model
(``NILEAIR_OLLAMA_URL``). Model names come from ``NILEAIR_AGENT_MODEL`` and
``NILEAIR_EXTRACTOR_MODEL`` either way.
"""

from __future__ import annotations

import os

from contracts.runtime import Env
from llm_client import settings
from llm_client.interface import LLMClient, ProviderError

PROVIDER_ENV = "NILEAIR_LLM_PROVIDER"
OLLAMA_URL_ENV = "NILEAIR_OLLAMA_URL"


def from_env() -> LLMClient:
    provider = os.environ.get(PROVIDER_ENV, "").strip().lower() or settings.DEFAULT_PROVIDER
    if provider in settings.PROVIDERS:
        from llm_client.anthropic_client import AnthropicClient

        return AnthropicClient()
    if provider == "ollama":
        from llm_client.ollama_client import OllamaClient

        return OllamaClient(
            os.environ.get(OLLAMA_URL_ENV, "http://host.docker.internal:11434"),
            agent_model=os.environ.get(Env.AGENT_MODEL) or None,
            extractor_model=os.environ.get(Env.EXTRACTOR_MODEL) or None,
        )
    raise ProviderError(f"unknown {PROVIDER_ENV}: {provider!r}")
