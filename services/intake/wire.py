"""The JSON that crosses between the web app and svc-intake (R-01, RG-01). Owner: Ganna.

The web app sends a receipt with the case and window from its own server-side session, and
gets back the same ``SubmitOutcome`` the pipeline returns. Both sides use these functions, so
the format is written down once.
"""

from __future__ import annotations

import base64
import binascii
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from contracts.case_facts import FactFlag
from intake.models import DisruptionWindow, Reason, SubmitOutcome, UploadStatus
from llm_client.redaction import Redacted

MAX_KNOWN_VALUES = 64  # the session's own identifiers to redact: a handful in practice


class ReceiptWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: date
    end: date


class ReceiptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    window: ReceiptWindow
    known: dict[str, Redacted] | None = None
    content: str  # base64 of the uploaded file

    @field_validator("known")
    @classmethod
    def _few_known_values(cls, known: dict[str, Redacted] | None) -> dict[str, Redacted] | None:
        if known is not None and (
            len(known) > MAX_KNOWN_VALUES or any(len(k) > 256 for k in known)
        ):
            raise ValueError("too many or too long known values")
        return known

    def file(self) -> bytes:
        try:
            return base64.b64decode(self.content, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("content is not base64") from None

    def disruption_window(self) -> DisruptionWindow:
        return DisruptionWindow(self.window.start, self.window.end)  # checks start <= end


def encode_request(
    case_id: str, window: DisruptionWindow, content: bytes, known: dict[str, Redacted] | None
) -> bytes:
    return (
        ReceiptRequest(
            case_id=case_id,
            window=ReceiptWindow(start=window.start, end=window.end),
            known=known,
            content=base64.b64encode(content).decode("ascii"),
        )
        .model_dump_json()
        .encode()
    )


def encode_outcome(outcome: SubmitOutcome) -> dict[str, Any]:
    return {
        "status": outcome.status.value,
        "upload_id": outcome.upload_id,
        "reason": outcome.reason.value if outcome.reason else None,
        "fact_id": outcome.fact_id,
        "flags": sorted(f.value for f in outcome.flags),
    }


def decode_outcome(data: Any) -> SubmitOutcome:
    """The reverse of ``encode_outcome``; anything else raises ValueError."""
    try:
        reason, flags = data["reason"], data["flags"]
        upload_id, fact_id = data["upload_id"], data["fact_id"]
        if not all(v is None or isinstance(v, str) for v in (reason, upload_id, fact_id)):
            raise ValueError("unexpected field type")
        if not isinstance(flags, list):
            raise ValueError("flags must be a list")
        return SubmitOutcome(
            status=UploadStatus(data["status"]),
            upload_id=upload_id,
            reason=Reason(reason) if reason is not None else None,
            fact_id=fact_id,
            flags=frozenset(FactFlag(f) for f in flags),
        )
    except (KeyError, TypeError) as e:
        raise ValueError("not a receipt outcome") from e
