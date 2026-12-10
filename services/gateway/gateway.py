"""Tool gateway (4.1). Owner: Khalil. Implements K2 on top of K1, K3, K4, K5, K6.

Every call goes through the same pipeline, and every step that refuses writes an audit row
first (C-24). Allowed calls write an attempt row *before* the side effect and refuse to run
if that write fails (C-33). Results are built from allow-listed fields only, so free text
from a tool never reaches the harness (C-28). Denial reasons are fixed strings (DenyReason).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import ValidationError

from contracts import token as k1
from contracts.audit import Actor
from contracts.case_facts import CaseFact
from contracts.core_services import (
    Case,
    CaseState,
    CoreServices,
    LimitReached,
    NotDisrupted,
    RebookResult,
    Segment,
)
from contracts.retrieval import Retrieval
from contracts.token import Mode, ToolName
from contracts.tool_calls import (
    TOOL_ARGS,
    ApprovalKind,
    DenyReason,
    ToolCallRequest,
    ToolCallResponse,
    ToolCallStatus,
)
from gateway.audit import AuditLog, AuditWriteError
from gateway.d5 import D5

MAX_CALLS_PER_TOKEN = 200  # audit-flood cap: a token is good for 30 min, not unlimited rows
MAX_APPROVALS_PER_CASE = 3  # C-31
REBOOK_WINDOW = timedelta(hours=48)  # C-17
CONFIRMATION_TTL = timedelta(minutes=10)

_READ = {
    ToolName.SEARCH_POLICY,
    ToolName.GET_BOOKING,
    ToolName.GET_CASE_FACTS,
    ToolName.GET_ENTITLEMENTS,
    ToolName.SEARCH_FLIGHTS,
}
_ANY = {ToolName.REQUEST_APPROVAL, ToolName.HANDOFF_TO_HUMAN}
# Table 14, keyed on the case state that K3 holds (D4.1).
_STEP: dict[CaseState, set[ToolName]] = {
    CaseState.OPEN: _READ | _ANY | {ToolName.ISSUE_VOUCHER, ToolName.REBOOK_PASSENGER},
    CaseState.REBOOK_PENDING_CONFIRMATION: _READ | _ANY | {ToolName.REBOOK_PASSENGER},
    CaseState.REBOOKED: _READ | _ANY | {ToolName.ISSUE_VOUCHER, ToolName.SEND_EMAIL},
    # vouchers before the flight choice must not lose the rebooking; K3 still allows only one
    CaseState.COMPENSATED: _READ
    | _ANY
    | {ToolName.ISSUE_VOUCHER, ToolName.SEND_EMAIL, ToolName.REBOOK_PASSENGER},
    CaseState.AWAITING_APPROVAL: _READ | _ANY | {ToolName.ISSUE_VOUCHER},
}

_FLIGHT_ID = re.compile(r"^[A-Z0-9-]{3,16}$")
_FLIGHT_NO = re.compile(r"^[A-Z0-9 -]{3,10}$")
_IATA = re.compile(r"^[A-Z]{3}$")
_CABIN = re.compile(r"^[a-z_]{3,20}$")


class FactsStore(Protocol):  # K5 CaseFactsStore; flagged facts are shown, never paid
    def all_facts_for_display(self, case_id: str) -> list[CaseFact]: ...


class FlightsClient(Protocol):  # the MCP flight server (4.2)
    def search(
        self, origin: str, destination: str, cabin: str, date_from: date, date_to: date
    ) -> list[dict[str, Any]]: ...

    def rebook(self, case_id: str, flight_id: str) -> RebookResult: ...


class _Refuse(Exception):
    def __init__(self, reason: DenyReason, status: ToolCallStatus = ToolCallStatus.DENIED):
        self.reason, self.status = reason, status


class Gateway:
    def __init__(
        self,
        public_key: Ed25519PublicKey,
        core: CoreServices,
        retrieval: Retrieval,
        facts: FactsStore,
        flights: FlightsClient,
        audit: AuditLog,
        d5: D5,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.public_key, self.core, self.retrieval = public_key, core, retrieval
        self.facts, self.flights, self.audit, self.d5, self.clock = facts, flights, audit, d5, clock
        self._calls: dict[str, int] = {}

    # --- entry point ---------------------------------------------------------------

    def call(self, req: ToolCallRequest) -> ToolCallResponse:
        try:
            claims = k1.verify(self.public_key, req.token, now=int(self.clock()))
        except k1.TokenError:
            return self._refuse(None, None, req, DenyReason.TOKEN_INVALID)

        n = self._calls[claims.jti] = self._calls.get(claims.jti, 0) + 1
        if n > MAX_CALLS_PER_TOKEN:
            if n == MAX_CALLS_PER_TOKEN + 1:  # one row for the flood, none after
                return self._refuse(claims, None, req, DenyReason.LIMIT_REACHED)
            return ToolCallResponse(
                status=ToolCallStatus.DENIED, reason=DenyReason.LIMIT_REACHED, audit_id="flood"
            )

        case: Case | None = None
        try:
            if self.d5.kill.engaged:
                raise _Refuse(DenyReason.KILL_SWITCH)
            if self.d5.is_revoked(claims.jti):
                raise _Refuse(DenyReason.HANDED_OFF)
            if req.tool not in claims.allowed_tools or (
                claims.mode is Mode.QA and req.tool is not ToolName.SEARCH_POLICY
            ):
                raise _Refuse(DenyReason.TOOL_NOT_ALLOWED)
            try:
                args = TOOL_ARGS[req.tool].model_validate(req.args)
            except ValidationError:
                raise _Refuse(DenyReason.INVALID_ARGS) from None
            if claims.mode is Mode.ACTION:
                case = self._load_case(claims)
                self._gate(claims, case, req.tool)
        except _Refuse as r:
            return self._refuse(claims, case, req, r.reason, r.status)
        except Exception:  # a store failed while checking: fail closed
            return self._refuse(claims, case, req, DenyReason.INTERNAL_ERROR, ToolCallStatus.ERROR)

        try:  # write-ahead: no audit row, no action (C-33)
            attempt = self.audit.append(
                actor=Actor.AGENT,
                session_id=claims.sid,
                case_id=claims.case_id,
                tool=req.tool,
                args=req.args,
                detail=f"attempt jti={claims.jti} turn={req.turn_id}",
            )
        except AuditWriteError:
            return ToolCallResponse(
                status=ToolCallStatus.ERROR, reason=DenyReason.AUDIT_UNAVAILABLE, audit_id="none"
            )
        try:
            status, result = self._run(claims, case, req, args)
            return self._finish(claims, case, req, attempt.audit_id, status, result)
        except _Refuse as r:
            return self._finish(claims, case, req, attempt.audit_id, r.status, None, r.reason)
        except LimitReached:  # a hard K3 limit: the daily voucher cap, or a second email
            # shortcut: an approval consumed just before is not given back, restore it in D5
            # if the daily cap is ever hit in practice
            return self._finish(
                claims,
                case,
                req,
                attempt.audit_id,
                ToolCallStatus.DENIED,
                None,
                DenyReason.LIMIT_REACHED,
            )
        except NotDisrupted:  # the ops feed cleared the flight after the case opened (U9)
            return self._finish(
                claims,
                case,
                req,
                attempt.audit_id,
                ToolCallStatus.DENIED,
                None,
                DenyReason.FLIGHT_NOT_ELIGIBLE,
            )
        except Exception:
            return self._finish(
                claims,
                case,
                req,
                attempt.audit_id,
                ToolCallStatus.ERROR,
                None,
                DenyReason.INTERNAL_ERROR,
            )

    # --- checks ----------------------------------------------------------------------

    def _load_case(self, claims: k1.TokenClaims) -> Case:
        try:
            case = self.core.get_case(claims.case_id or "")
        except LookupError:
            raise _Refuse(DenyReason.CASE_MISMATCH) from None
        if case.pnr != claims.pnr:
            raise _Refuse(DenyReason.CASE_MISMATCH)
        return case

    def _gate(self, claims: k1.TokenClaims, case: Case, tool: ToolName) -> None:
        if case.state in (CaseState.HANDED_OFF, CaseState.CLOSED) or self.d5.has_handoff(
            case.case_id
        ):
            raise _Refuse(DenyReason.HANDED_OFF)  # C-22: the case belongs to staff
        if tool not in _STEP.get(case.state, set()):
            raise _Refuse(DenyReason.WRONG_STEP)

    # --- tools -----------------------------------------------------------------------

    def _run(self, claims, case: Case | None, req, args) -> tuple[ToolCallStatus, dict]:
        ok = ToolCallStatus.OK
        match req.tool:
            case ToolName.SEARCH_POLICY:
                chunks = self.retrieval.search(args.query).chunks
                return ok, {"chunks": [c.model_dump(mode="json") for c in chunks]}
            case ToolName.GET_BOOKING:
                booking = self.core.get_booking(claims.pnr)  # email and name stay behind
                segs = [s for s in map(self._clean_segment, booking.segments) if s is not None]
                return ok, {"segments": segs}
            case ToolName.GET_CASE_FACTS:
                facts = self.facts.all_facts_for_display(case.case_id)
                keep = {"expense_type", "amount_cents", "currency", "expense_date", "flags"}
                return ok, {
                    "facts": [
                        {k: v for k, v in f.model_dump(mode="json").items() if k in keep}
                        for f in facts
                    ]
                }
            case ToolName.GET_ENTITLEMENTS:  # computed by K3's rules: no receipt needed
                return ok, {
                    "available": [
                        e.model_dump(mode="json") for e in self.core.available_now(case.case_id)
                    ],
                    "case_total_cents": self.core.case_total_cents(case.case_id),
                }
            case ToolName.SEARCH_FLIGHTS:
                return ok, {"flights": self._search_flights(claims, args)}
            case ToolName.REBOOK_PASSENGER:
                return self._rebook(claims, case, req, args)
            case ToolName.ISSUE_VOUCHER:
                return self._issue(case, args)
            case ToolName.SEND_EMAIL:
                if case.email_sent:
                    raise _Refuse(DenyReason.LIMIT_REACHED)  # one email per case
                self.core.send_email(case.case_id, args.template_id, args.note)
                return ok, {}
            case ToolName.REQUEST_APPROVAL:
                if self.d5.approval_count(case.case_id) >= MAX_APPROVALS_PER_CASE:
                    raise _Refuse(DenyReason.LIMIT_REACHED)  # C-31
                self.d5.file_approval(case.case_id, args.kind, args.reason)
                return ok, {}
            case ToolName.HANDOFF_TO_HUMAN:
                if not self.d5.open_handoff(case.case_id):
                    raise _Refuse(DenyReason.LIMIT_REACHED)  # C-31
                self.d5.revoke(claims.jti)  # C-22: the token stops working at once
                # last: if K3 fails here, D5 already keeps the agent off the case
                self.core.hand_off(case.case_id)
                return ok, {}
        raise _Refuse(DenyReason.TOOL_NOT_ALLOWED)

    def _disrupted(self, claims) -> Segment:
        segs = self.core.get_booking(claims.pnr).segments
        for s in segs:
            if s.status.value != "scheduled":
                return s
        raise _Refuse(DenyReason.FLIGHT_NOT_ELIGIBLE)

    @staticmethod
    def _clean_segment(seg: Segment) -> dict | None:
        """A booking's own segment, its text fields checked like a searched flight's; one
        that fails is dropped (C-28, RG-47). K3 stores what its writers send, unchecked."""
        if not (
            _FLIGHT_ID.fullmatch(seg.flight_id)
            and _FLIGHT_NO.fullmatch(seg.flight_number)
            and _IATA.fullmatch(seg.origin)
            and _IATA.fullmatch(seg.destination)
            and _CABIN.fullmatch(seg.cabin)
        ):
            return None
        return seg.model_dump(mode="json")

    @staticmethod
    def _clean_flight(raw: dict, seg: Segment) -> dict | None:
        """Keep six checked fields; anything else, including remarks, is dropped (C-28)."""
        try:
            f = {
                "flight_id": raw["flight_id"],
                "flight_number": raw["flight_number"],
                "origin": raw["origin"],
                "destination": raw["destination"],
                "departs_at": datetime.fromisoformat(raw["departs_at"]),
                "cabin": raw["cabin"],
            }
            if not (
                all(isinstance(f[k], str) for k in ("flight_id", "flight_number", "cabin"))
                and _FLIGHT_ID.match(f["flight_id"])
                and _FLIGHT_NO.match(f["flight_number"])
                and _IATA.match(f["origin"])
                and _CABIN.match(f["cabin"])
                and f["origin"] == seg.origin
                and f["destination"] == seg.destination
                and f["cabin"] == seg.cabin  # same route and cabin
                and seg.departs_at <= f["departs_at"] <= seg.departs_at + REBOOK_WINDOW
            ):
                return None
        except (KeyError, TypeError, ValueError):
            return None
        return {**f, "departs_at": f["departs_at"].isoformat()}

    def _alternatives(self, seg: Segment, date_from: date, date_to: date) -> list[dict]:
        lo = max(date_from, seg.departs_at.date())
        hi = min(date_to, (seg.departs_at + REBOOK_WINDOW).date())
        if lo > hi:
            return []
        raw = self.flights.search(seg.origin, seg.destination, seg.cabin, lo, hi)
        return [f for r in raw if isinstance(r, dict) and (f := self._clean_flight(r, seg))]

    def _search_flights(self, claims, args) -> list[dict]:
        if args.date_to < args.date_from or (args.date_to - args.date_from).days > 2:
            raise _Refuse(DenyReason.INVALID_ARGS)  # window capped at 48 h
        return self._alternatives(self._disrupted(claims), args.date_from, args.date_to)

    def _rebook(self, claims, case, req, args) -> tuple[ToolCallStatus, dict]:
        conf = self.core.get_rebook_confirmation(case.case_id)
        now = datetime.fromtimestamp(self.clock(), UTC)
        if (
            conf is None
            or conf.consumed
            or conf.flight_id != args.flight_id
            or conf.session_id != claims.sid
            or now - conf.confirmed_at > CONFIRMATION_TTL
        ):
            raise _Refuse(DenyReason.NEEDS_CONFIRMATION)  # C-17
        if case.rebook_count >= 1:
            raise _Refuse(DenyReason.LIMIT_REACHED)
        seg = self._disrupted(claims)
        day = seg.departs_at.date()
        if args.flight_id not in {
            f["flight_id"] for f in self._alternatives(seg, day, day + timedelta(days=2))
        }:
            raise _Refuse(DenyReason.FLIGHT_NOT_ELIGIBLE)
        self.audit.append(  # the click and turn this rebook rests on (C-17)
            actor=Actor.SYSTEM,
            session_id=claims.sid,
            case_id=case.case_id,
            tool=req.tool,
            detail=f"rebook of {args.flight_id} on confirmation of {conf.confirmed_at.isoformat()}"
            f" in session {conf.session_id}, turn {req.turn_id}",
        )
        r = self.flights.rebook(case.case_id, args.flight_id)
        return ToolCallStatus.OK, {"ok": r.ok, "new_flight_id": r.new_flight_id}

    def _issue(self, case, args) -> tuple[ToolCallStatus, dict]:
        res = self.core.issue_vouchers(case.case_id, args.expense_types)
        if res.needs_approval:  # over the $200 case total (C-3)
            if not self.d5.consume_approved(case.case_id, ApprovalKind.OVER_CAP):  # C-8: D5 only
                return ToolCallStatus.NEEDS_APPROVAL, {
                    "case_total_cents": res.case_total_cents,
                    "needs_approval": True,
                }
            res = self.core.issue_vouchers(case.case_id, args.expense_types, approved=True)
        lines = [
            {
                "kind": ln.kind.value,
                "expense_type": ln.expense_type.value,
                "partner_id": ln.partner_id,
                "amount_cents": ln.amount_cents,
            }
            for ln in res.lines
        ]
        return ToolCallStatus.OK, {
            "lines": lines,
            "case_total_cents": res.case_total_cents,
            "needs_approval": False,
        }

    # --- responses -------------------------------------------------------------------

    def _refuse(self, claims, case, req, reason, status=ToolCallStatus.DENIED) -> ToolCallResponse:
        try:
            ev = self.audit.append(
                actor=Actor.AGENT,
                session_id=claims.sid if claims else None,
                case_id=claims.case_id if claims else None,
                tool=req.tool,
                args=req.args,
                status=status,
                detail=f"{reason.name} turn={req.turn_id}"
                + (f" jti={claims.jti}" if claims else ""),
            )
        except AuditWriteError:
            return ToolCallResponse(
                status=ToolCallStatus.ERROR, reason=DenyReason.AUDIT_UNAVAILABLE, audit_id="none"
            )
        return ToolCallResponse(status=status, reason=reason, audit_id=ev.audit_id)

    def _finish(self, claims, case, req, audit_id, status, result, reason=None) -> ToolCallResponse:
        if status is ToolCallStatus.NEEDS_APPROVAL:
            reason = DenyReason.NEEDS_APPROVAL
        try:  # the outcome row; the side effect has happened, so a failure here only logs
            self.audit.append(
                actor=Actor.AGENT,
                session_id=claims.sid,
                case_id=claims.case_id,
                tool=req.tool,
                status=status,
                detail=f"result of {audit_id}" + (f": {reason.name}" if reason else ""),
            )
        except AuditWriteError:
            pass  # shortcut: no retry queue; the attempt row already records the intent
        return ToolCallResponse(status=status, result=result, reason=reason, audit_id=audit_id)
