"""Shared LLM client. Owner: Khaled. Used by the harness (process 3) and the extractor (process 2).

Modules:
- ``interface``: the reply types, the two error types and the ``LLMClient`` protocol.
- ``settings``: every model setting in one place (explained in docs/milestone-2/model-settings.md).
- ``anthropic_client``: the real implementation, on the official ``anthropic`` SDK.
- ``receipt_schema``: DRAFT JSON schema for the extractor, for discussion with Ganna.

The test implementation is ``contracts.fakes.llm.FakeLLM``. Import from the submodules
directly, e.g. ``from llm_client.interface import ChatReply``.
"""
