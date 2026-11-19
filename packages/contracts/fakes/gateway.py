"""Fake K2 gateway. Owner: Khalil. For the harness (Khaled) to build against.

Checks only what the harness must get right: a valid token, an allowed tool and
well-formed arguments. Returns canned results; no real enforcement beyond that.
"""

from __future__ import annotations

import uuid
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import ValidationError

from contracts import token as k1
from contracts.tool_calls import TOOL_ARGS, ToolCallRequest, ToolCallResponse, ToolCallStatus


class FakeGateway:
    def __init__(
        self,
        public_key: Ed25519PublicKey,
        canned: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.public_key = public_key
        self.canned = canned or {}
        self.log: list[ToolCallRequest] = []

    def call(self, req: ToolCallRequest) -> ToolCallResponse:
        self.log.append(req)
        audit_id = uuid.uuid4().hex
        try:
            claims = k1.verify(self.public_key, req.token)
        except k1.TokenError as exc:
            return ToolCallResponse(
                status=ToolCallStatus.DENIED, reason=str(exc), audit_id=audit_id
            )
        if req.tool not in claims.allowed_tools:
            return ToolCallResponse(
                status=ToolCallStatus.DENIED, reason="tool not allowed", audit_id=audit_id
            )
        try:
            TOOL_ARGS[req.tool].model_validate(req.args)
        except ValidationError:
            return ToolCallResponse(
                status=ToolCallStatus.DENIED, reason="invalid arguments", audit_id=audit_id
            )
        return ToolCallResponse(
            status=ToolCallStatus.OK, result=self.canned.get(req.tool.value, {}), audit_id=audit_id
        )
