"""K2 - Tool-call API. Provider: Khalil (gateway). Consumer: Khaled (harness).

Status: DRAFT - Khalil to confirm by Fri 20 Nov 2026.

Endpoint: ``POST /v1/tool-calls``. The harness attaches the capability token itself (K1);
the model never sees it. Argument shapes below come from the M1 tool inventory (Table 5).
Note what is *absent*: no PNR, case ID, amount, recipient, route or approver argument.
Those come from the token and case state, not from the model.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from contracts.token import ToolName


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SearchPolicyArgs(_Args):
    query: str = Field(min_length=1, max_length=500)


class GetBookingArgs(_Args):
    pass  # PNR comes from the token


class GetCaseFactsArgs(_Args):
    pass  # case_id comes from the token


class GetEntitlementsArgs(_Args):
    pass  # case_id comes from the token


class SearchFlightsArgs(_Args):
    date_from: date
    date_to: date  # route is fixed from the booking; window capped at 48 h by the gateway


class RebookPassengerArgs(_Args):
    flight_id: str = Field(pattern=r"^[A-Z0-9-]{3,16}$")


class ExpenseType(StrEnum):
    HOTEL = "hotel"
    MEAL = "meal"
    TRANSPORT = "transport"
    OTHER_RECEIPTED = "other_receipted"


class IssueVoucherArgs(_Args):
    expense_types: frozenset[ExpenseType] = Field(min_length=1)  # no amount, ever


class SendEmailArgs(_Args):
    template_id: str = Field(pattern=r"^[a-z0-9_]{1,40}$")
    note: str | None = Field(default=None, max_length=300)  # filtered by C-10


class ApprovalKind(StrEnum):
    OVER_CAP = "over_cap"
    EXCEPTION = "exception"


class RequestApprovalArgs(_Args):
    kind: ApprovalKind
    reason: str = Field(min_length=1, max_length=300)  # never a status or approver (C-35)


class HandoffToHumanArgs(_Args):
    reason: str = Field(min_length=1, max_length=300)


TOOL_ARGS: dict[ToolName, type[_Args]] = {
    ToolName.SEARCH_POLICY: SearchPolicyArgs,
    ToolName.GET_BOOKING: GetBookingArgs,
    ToolName.GET_CASE_FACTS: GetCaseFactsArgs,
    ToolName.GET_ENTITLEMENTS: GetEntitlementsArgs,
    ToolName.SEARCH_FLIGHTS: SearchFlightsArgs,
    ToolName.REBOOK_PASSENGER: RebookPassengerArgs,
    ToolName.ISSUE_VOUCHER: IssueVoucherArgs,
    ToolName.SEND_EMAIL: SendEmailArgs,
    ToolName.REQUEST_APPROVAL: RequestApprovalArgs,
    ToolName.HANDOFF_TO_HUMAN: HandoffToHumanArgs,
}


class ToolCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(max_length=4096)
    tool: ToolName
    args: dict[str, Any]  # validated against TOOL_ARGS[tool] by the gateway
    turn_id: str = Field(min_length=1, max_length=64)


class ToolCallStatus(StrEnum):
    OK = "ok"
    DENIED = "denied"
    NEEDS_APPROVAL = "needs_approval"
    ERROR = "error"


class DenyReason(StrEnum):
    """The only reasons the gateway ever returns (DD-31). Fixed strings: never built from
    arguments, token contents or exception text, so a reason cannot carry injected text."""

    TOKEN_INVALID = "invalid token"  # noqa: S105 (a message, not a secret)
    TOOL_NOT_ALLOWED = "tool not allowed"
    INVALID_ARGS = "invalid arguments"
    CASE_MISMATCH = "token does not match the case"
    WRONG_STEP = "tool not allowed at this step"
    HANDED_OFF = "case belongs to staff"
    KILL_SWITCH = "agent actions are stopped"
    NEEDS_CONFIRMATION = "passenger confirmation needed"
    FLIGHT_NOT_ELIGIBLE = "flight not eligible"
    NEEDS_APPROVAL = "supervisor approval needed"
    LIMIT_REACHED = "limit reached"
    AUDIT_UNAVAILABLE = "audit unavailable"
    INTERNAL_ERROR = "internal error"


class ToolCallResponse(BaseModel):
    status: ToolCallStatus
    result: dict[str, Any] | None = None  # tool output; goes back into model context as data
    reason: str | None = Field(default=None, max_length=200)  # one of DenyReason from the gateway
    audit_id: str
