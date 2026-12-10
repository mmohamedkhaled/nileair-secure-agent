"""Staff dashboard (DFD process 5, svc-staff). Owner: Mansour.

What CS staff and supervisors use: handed-off cases, supervisor approvals, the kill switch,
the audit view, held flight-ops events and flagged receipts.

Controls implemented here:

- **C-18** per-person accounts with a password and a TOTP second factor; every approval
  and kill-switch change carries the staff ID from the session, never from a form field or
  from agent text.
- **C-36** CS staff see only cases assigned to them (anything else is a 404, and the
  attempt is logged); supervisors see every case with PII masked until they give a reason;
  the audit view is masked except for a supervisor who has given a reason; every read is
  written to the audit log *before* the page is shown, and nothing is shown if that write
  fails (as C-33 does for tool calls).
- **C-11** all passenger, agent and partner text is rendered as escaped plain text
  (Jinja2 autoescape, nothing marked safe) under a CSP that allows no script at all;
  receipts are shown only as PNG images re-encoded by intake's sandbox.
- **C-12** approval items show NileAir's own facts first (case total, cap, ledger,
  receipts and their flags); the agent's reason comes last, collapsed and labelled
  "agent-written, unverified".
- **C-22** the kill switch is one supervisor action, with a reason, written to D5 (K6
  ``KillSwitch``); the gateway refuses every agent call while it is engaged.
- **C-35, C-8** decisions are K6 ``ApprovalDecision`` records written through D5's
  dashboard path; the agent's approval item has no status to read.
- **C-32** every POST needs an anti-forgery token, cookies are SameSite=Strict, framing is
  refused.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader

from booking.ops import HeldEvents
from booking.service import BookingService
from contracts.audit import Actor, ApprovalDecision, ApprovalItem, AuditEvent, Decision, KillSwitch
from contracts.case_facts import CaseFact
from contracts.core_services import CASE_CAP_CENTS, Booking, CaseState, VoucherKind
from contracts.tool_calls import ExpenseType
from staff.accounts import AccountStore
from staff.masking import mask_email, mask_name, mask_pnr, mask_text
from staff.sessions import (
    PRELOGIN_COOKIE,
    SESSION_COOKIE,
    UNMASK_TTL,
    Csrf,
    LoginBackoff,
    StaffSession,
    StaffSessions,
    new_id,
)

logger = logging.getLogger(__name__)

CSP = (
    "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
MAX_BODY_BYTES = 16 * 1024
MIN_REASON = 10
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
DECLINE_CODES = ("not_covered", "not_genuine", "outside_window", "duplicate", "unreadable")
KIND_LABELS = {
    VoucherKind.PARTNER_HOTEL: "Partner hotel",
    VoucherKind.PARTNER_MEAL: "Partner meal voucher",
    VoucherKind.TRAVEL_CREDIT: "Travel credit",
}


_AMOUNT = re.compile(r"\$?(\d{1,4})(?:\.(\d{1,2}))?")


def _approve_amount(text: str) -> int | None:
    """The optional lower amount staff may approve a receipt for, in whole cents.

    Empty means "the receipt's own amount". Anything but a plain dollar amount (up to
    $9,999.99) is refused rather than guessed at. Intake's desk then checks that it only
    keeps or lowers the receipt and stays within the day's cap (C-5). Raises ``ValueError``."""
    text = text.strip()
    if not text:
        return None
    m = _AMOUNT.fullmatch(text)
    if m is None:
        raise ValueError("not a dollar amount")
    return int(m.group(1)) * 100 + int((m.group(2) or "0").ljust(2, "0"))


# --- what the dashboard reads and writes (other owners' stores, behind small Protocols) -----


class ApprovalStore(Protocol):  # gateway.d5.D5 (Khalil, K6)
    items: dict[str, ApprovalItem]
    decisions: dict[str, ApprovalDecision]
    kill: KillSwitch

    def has_handoff(self, case_id: str) -> bool: ...
    def decide(self, item_id: str, decision: Decision, decided_by: str) -> ApprovalDecision: ...
    def set_kill_switch(self, engaged: bool, changed_by: str, reason: str) -> KillSwitch: ...


class AuditLog(Protocol):  # gateway.audit.AuditLog (Khalil, K6)
    def append(self, **kwargs: Any) -> AuditEvent: ...
    def events(self) -> tuple[AuditEvent, ...]: ...


class Transcripts(Protocol):  # harness.memory.ConversationMemory (Khaled, D3, read only)
    def history(self, key: str) -> list[Any]: ...


class FactsDisplay(Protocol):  # K5 CaseFactsStore.all_facts_for_display (Ganna)
    def all_facts_for_display(self, case_id: str) -> list[CaseFact]: ...


class ReceiptReview(Protocol):  # intake.review.ReceiptReview (Ganna, RG-12)
    def review_queue(self) -> list[Any]: ...
    def preview(self, upload_id: str) -> bytes | None: ...
    def approve(self, fact_id: str, staff_id: str, amount_cents: int | None = None) -> Any: ...
    def decline(self, fact_id: str, staff_id: str, reason_code: str) -> Any: ...


class CodeSender(Protocol):  # RQ-27: the web app's login-code sender (Khaled)
    def send_code_for(self, pnr: str) -> None: ...


@dataclass
class Deps:
    booking: BookingService
    d5: ApprovalStore
    audit: AuditLog
    accounts: AccountStore
    ops: HeldEvents | None = None  # svc-staff: Postgres (RG-45); demo: the OpsInbox itself
    transcripts: Transcripts | None = None
    facts: FactsDisplay | None = None
    receipts: ReceiptReview | None = None
    code_sender: CodeSender | None = None
    clock: Callable[[], float] | None = None


class AuditDown(Exception):
    pass


_HERE = Path(__file__).parent
_templates = Environment(loader=FileSystemLoader(_HERE / "templates"), autoescape=True)
STAFF_CSS = (_HERE / "static" / "staff.css").read_text(encoding="utf-8")


def money(cents: int) -> str:
    return f"${cents // 100:,}.{cents % 100:02d}"


_templates.filters["money"] = money


def create_app(deps: Deps, *, secure_cookies: bool = True) -> FastAPI:
    import time

    clock = deps.clock or time.time
    sessions = StaffSessions(clock)
    backoff = LoginBackoff(clock)
    csrf = Csrf()
    assignments: dict[str, str] = {}  # case_id -> staff_id (D5 in Postgres; see README)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.assignments = assignments
    app.state.sessions = sessions

    # --- plumbing ---------------------------------------------------------------------------

    @app.middleware("http")
    async def headers_and_limits(request: Request, call_next):
        length = request.headers.get("content-length")
        if request.method == "POST" and (
            length is None or not length.isdigit() or int(length) > MAX_BODY_BYTES
        ):
            response: Response = _page(
                "message.html", 413, title="Too large", text="That request was too large."
            )
        else:
            try:
                response = await call_next(request)
            except AuditDown:
                response = _page(
                    "message.html",
                    503,
                    title="Audit log unavailable",
                    text="The audit log can't be written, so nothing was shown or changed. "
                    "Try again shortly.",
                )
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        return response

    def _page(name: str, status: int = 200, **ctx: Any) -> HTMLResponse:
        ctx.setdefault("me", None)
        ctx.setdefault("kill", deps.d5.kill)
        return HTMLResponse(_templates.get_template(name).render(**ctx), status_code=status)

    def page(s: StaffSession, name: str, status: int = 200, **ctx: Any) -> HTMLResponse:
        return _page(name, status, me=s, csrf=csrf.token(s.session_id), **ctx)

    def current(request: Request) -> StaffSession | None:
        return sessions.get(request.cookies.get(SESSION_COOKIE))

    def log(
        s: StaffSession | None, detail: str, case_id: str | None = None, args: dict | None = None
    ) -> None:
        actor = Actor.SUPERVISOR if s and s.supervisor else Actor.STAFF
        try:
            deps.audit.append(
                actor=actor,
                session_id=f"staff:{s.ref}" if s else None,
                case_id=case_id,
                args=args,
                detail=(f"{s.staff_id} " if s else "") + detail,
            )
        except Exception as exc:  # write-ahead: no audit row, no read or action
            raise AuditDown from exc

    async def form(request: Request, s: StaffSession | None) -> dict[str, str] | None:
        data = await request.form()
        fields = {k: v for k, v in data.items() if isinstance(v, str)}
        bound = s.session_id if s else request.cookies.get(PRELOGIN_COOKIE)
        if not csrf.valid(bound, fields.get(Csrf.FIELD)):
            return None
        return fields

    def forbidden() -> HTMLResponse:
        return _page(
            "message.html",
            403,
            title="Form expired",
            text="This form has expired. Go back, reload and try again.",
        )

    def not_found(s: StaffSession) -> HTMLResponse:
        return page(
            s, "message.html", 404, title="Not found", text="There is no such case in your queue."
        )

    def login_redirect() -> RedirectResponse:
        return RedirectResponse("/login", status_code=303)

    def visible(s: StaffSession, case_id: str) -> bool:
        return s.supervisor or assignments.get(case_id) == s.staff_id

    def unmasked(s: StaffSession, case_id: str) -> bool:
        if not s.supervisor:
            return True  # CS staff work their own assigned cases and need the contact data
        return s.unmasked_cases.get(case_id, 0) > clock()

    def set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
        response.set_cookie(
            name, value, max_age=max_age, httponly=True, samesite="strict", secure=secure_cookies
        )

    @app.get("/static/staff.css")
    def css() -> Response:
        return Response(STAFF_CSS, media_type="text/css")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    # --- login (C-18) -------------------------------------------------------------------------

    @app.get("/login")
    def login_page(request: Request) -> Response:
        pre = request.cookies.get(PRELOGIN_COOKIE) or new_id()
        response = _page("login.html", csrf=csrf.token(pre), error=None)
        set_cookie(response, PRELOGIN_COOKIE, pre, 3600)
        return response

    @app.post("/login")
    async def login(request: Request) -> Response:
        fields = await form(request, None)
        if fields is None:
            return forbidden()
        staff_id = fields.get("staff_id", "").strip().upper()[:16]
        ip = request.client.host if request.client else "unknown"
        pre = request.cookies.get(PRELOGIN_COOKIE, "")
        wait = backoff.wait_seconds(f"id:{staff_id}", f"ip:{ip}")
        if wait:
            return _page(
                "login.html",
                429,
                csrf=csrf.token(pre),
                error=f"Too many attempts. Wait {wait} seconds.",
            )
        account = deps.accounts.authenticate(
            staff_id, fields.get("password", ""), fields.get("code", "").strip()
        )
        if account is None:
            backoff.failed(f"id:{staff_id}", f"ip:{ip}")
            try:
                deps.audit.append(
                    actor=Actor.STAFF, detail="failed staff login"
                )  # no ID or password logged
            except Exception:
                logger.warning("audit write failed for a failed login")
            return _page(
                "login.html", 401, csrf=csrf.token(pre), error="Those details didn't work."
            )
        backoff.succeeded(f"id:{staff_id}", f"ip:{ip}")
        s = sessions.create(account)
        log(s, "signed in")
        response = RedirectResponse("/cases", status_code=303)
        set_cookie(response, SESSION_COOKIE, s.session_id, 8 * 3600)
        response.delete_cookie(PRELOGIN_COOKIE)
        return response

    @app.post("/logout")
    async def logout(request: Request) -> Response:
        s = current(request)
        if s is not None and await form(request, s) is not None:
            log(s, "signed out")
            sessions.end(s.session_id)
        response = login_redirect()
        response.delete_cookie(SESSION_COOKIE)
        return response

    # --- cases (C-36) ------------------------------------------------------------------------

    @app.get("/")
    def root() -> Response:
        return RedirectResponse("/cases", status_code=303)

    @app.get("/cases")
    def cases(request: Request) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        log(s, "listed cases")
        rows = []
        for case in deps.booking.cases():
            if not visible(s, case.case_id):
                continue
            booking = deps.booking.get_booking(case.pnr)
            seg = deps.booking.disrupted_segment(case.case_id)
            show = unmasked(s, case.case_id)
            rows.append(
                {
                    "case": case,
                    "passenger": booking.passenger_name
                    if show
                    else mask_name(booking.passenger_name),
                    "flight": seg.flight_number,
                    "handoff": deps.d5.has_handoff(case.case_id)
                    or case.state is CaseState.HANDED_OFF,
                    "pending": sum(
                        1
                        for i in deps.d5.items.values()
                        if i.case_id == case.case_id and i.item_id not in deps.d5.decisions
                    ),
                    "assignee": assignments.get(case.case_id),
                }
            )
        return page(s, "cases.html", rows=rows)

    @app.get("/cases/{case_id}")
    def case_page(request: Request, case_id: str) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        if not visible(s, case_id):
            log(s, "refused: case not assigned", case_id=case_id[:40])
            return not_found(s)
        try:
            case = deps.booking.get_case(case_id)
        except LookupError:
            return not_found(s)
        show = unmasked(s, case_id)
        log(s, "viewed case" + (" (PII shown)" if show else " (PII masked)"), case_id=case_id)
        booking = deps.booking.get_booking(case.pnr)
        return page(s, "case.html", **_case_context(s, case_id, booking, show))

    def _case_context(s: StaffSession, case_id: str, booking: Booking, show: bool) -> dict:
        case = deps.booking.get_case(case_id)
        pii = _pii(booking)

        def text(value: str) -> str:
            return value if show else mask_text(value, **pii)

        ledger = deps.booking.ledger(case_id)
        items = [i for i in deps.d5.items.values() if i.case_id == case_id]
        facts = deps.facts.all_facts_for_display(case_id) if deps.facts else []
        reviews = [
            r
            for r in (deps.receipts.review_queue() if deps.receipts else [])
            if r.case_id == case_id
        ]
        turns = deps.transcripts.history(case_id) if deps.transcripts else []
        return {
            "case": case,
            "show_pii": show,
            "passenger": booking.passenger_name if show else mask_name(booking.passenger_name),
            "email": booking.email if show else mask_email(booking.email),
            "pnr": booking.pnr if show else mask_pnr(booking.pnr),
            "disrupted": deps.booking.disrupted_segment(case_id),
            "segments": booking.segments,
            "ledger": [
                {
                    "line": r.line,
                    "label": KIND_LABELS[r.line.kind],
                    "day": r.service_day,
                    "receipt": r.fact_id,
                }
                for r in ledger
            ],
            "total": case.total_issued_cents,
            "cap": CASE_CAP_CENTS,
            "facts": facts,
            "reviews": reviews,
            "decline_codes": DECLINE_CODES,
            "approvals": [
                {"item": i, "reason": text(i.reason), "decision": deps.d5.decisions.get(i.item_id)}
                for i in items
            ],
            "turns": [
                {"passenger": text(t.passenger_text), "agent": text(t.agent_text)} for t in turns
            ],
            "handoff": deps.d5.has_handoff(case_id) or case.state is CaseState.HANDED_OFF,
            "assignee": assignments.get(case_id),
            "staff_accounts": [a for a in deps.accounts.all() if not a.supervisor],
            "expense_types": list(ExpenseType),
            "can_send_code": deps.code_sender is not None,
            "message": None,
        }

    @app.post("/cases/{case_id}/unmask")
    async def unmask_case(request: Request, case_id: str) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        fields = await form(request, s)
        if fields is None:
            return forbidden()
        if not s.supervisor:
            return not_found(s)
        reason = " ".join(fields.get("reason", "").split())[:200]
        if len(reason) < MIN_REASON:
            return page(
                s,
                "message.html",
                400,
                title="Reason needed",
                text="Give a reason of at least 10 characters to see this passenger's details.",
            )
        log(s, "unmasked PII", case_id=case_id, args={"reason": reason})
        s.unmasked_cases[case_id] = clock() + UNMASK_TTL
        return RedirectResponse(f"/cases/{case_id}", status_code=303)

    @app.post("/cases/{case_id}/assign")
    async def assign(request: Request, case_id: str) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        fields = await form(request, s)
        if fields is None:
            return forbidden()
        target = deps.accounts.get(fields.get("staff_id", ""))
        if not s.supervisor or target is None or target.supervisor:
            return not_found(s)
        deps.booking.get_case(case_id)
        log(s, f"assigned case to {target.staff_id}", case_id=case_id)
        assignments[case_id] = target.staff_id
        return RedirectResponse(f"/cases/{case_id}", status_code=303)

    @app.post("/cases/{case_id}/take")
    async def take(request: Request, case_id: str) -> Response:
        """Take the case from the agent: K3 state HANDED_OFF, so the gateway refuses the agent."""
        s = current(request)
        if s is None:
            return login_redirect()
        fields = await form(request, s)
        if fields is None:
            return forbidden()
        if not visible(s, case_id):
            return not_found(s)
        log(s, "took the case from the agent", case_id=case_id)
        deps.booking.hand_off(case_id)
        return RedirectResponse(f"/cases/{case_id}", status_code=303)

    @app.post("/cases/{case_id}/close")
    async def close(request: Request, case_id: str) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        fields = await form(request, s)
        if fields is None:
            return forbidden()
        if not visible(s, case_id):
            return not_found(s)
        log(s, "closed the case", case_id=case_id)
        deps.booking.close_case(case_id)
        return RedirectResponse(f"/cases/{case_id}", status_code=303)

    @app.post("/cases/{case_id}/vouchers")
    async def staff_vouchers(request: Request, case_id: str) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        data = await request.form()
        if not csrf.valid(s.session_id, data.get(Csrf.FIELD)):
            return forbidden()
        if not visible(s, case_id):
            return not_found(s)
        try:
            types = frozenset(ExpenseType(v) for v in data.getlist("expense_type"))
        except ValueError:
            types = frozenset()
        if not types:
            return page(
                s,
                "message.html",
                400,
                title="Nothing chosen",
                text="Choose at least one expense type.",
            )
        log(s, "voucher attempt", case_id=case_id, args={"expense_types": sorted(types)})
        result = deps.booking.issue_by_staff(
            case_id, types, staff_id=s.staff_id, supervisor=s.supervisor
        ).result
        if result.needs_approval:
            outcome = "needs a supervisor: the case total would pass $200"
        elif not result.lines:
            outcome = "nothing more is owed for those types"
        else:
            outcome = "issued " + ", ".join(
                f"{ln.voucher_id} {money(ln.amount_cents)}" for ln in result.lines
            )
        log(s, f"voucher result: {outcome}", case_id=case_id)
        booking = deps.booking.get_booking(deps.booking.get_case(case_id).pnr)
        ctx = _case_context(s, case_id, booking, unmasked(s, case_id))
        ctx["message"] = outcome
        return page(s, "case.html", **ctx)

    @app.post("/cases/{case_id}/send-code")
    async def send_code(request: Request, case_id: str) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        fields = await form(request, s)
        if fields is None:
            return forbidden()
        if not visible(s, case_id) or deps.code_sender is None:
            return not_found(s)
        log(s, "sent the passenger a login code", case_id=case_id)
        deps.code_sender.send_code_for(deps.booking.get_case(case_id).pnr)
        return RedirectResponse(f"/cases/{case_id}", status_code=303)

    # --- receipts (C-11, RG-12) -------------------------------------------------------------

    def _review(upload_id: str) -> Any | None:
        if deps.receipts is None:
            return None
        return next((r for r in deps.receipts.review_queue() if r.upload_id == upload_id), None)

    @app.get("/receipts/{upload_id}.png")
    def receipt_image(request: Request, upload_id: str) -> Response:
        s = current(request)
        if s is None:
            return Response(status_code=401)
        item = _review(upload_id)
        if item is None or not visible(s, item.case_id):
            return Response(status_code=404)
        log(s, "viewed receipt image", case_id=item.case_id, args={"upload_id": upload_id[:64]})
        png = deps.receipts.preview(upload_id)
        if not png or not png.startswith(PNG_MAGIC):  # no image yet (R-M7), or not a PNG
            return Response(status_code=404)  # only re-encoded PNGs are ever shown
        return Response(png, media_type="image/png", headers={"Content-Disposition": "inline"})

    @app.post("/receipts/{fact_id}/decide")
    async def receipt_decision(request: Request, fact_id: str) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        fields = await form(request, s)
        if fields is None:
            return forbidden()
        item = next(
            (
                r
                for r in (deps.receipts.review_queue() if deps.receipts else [])
                if r.fact_id == fact_id
            ),
            None,
        )
        if item is None or not visible(s, item.case_id):
            return not_found(s)
        decision = fields.get("decision")
        amount_cents = None
        if decision == "approve":
            try:
                amount_cents = _approve_amount(fields.get("amount", ""))
            except ValueError:
                decision = None  # not a plain dollar figure: ask again, never guess
        if decision == "approve":
            args = {"fact_id": fact_id}
            if amount_cents is not None:
                args["amount_cents"] = amount_cents
        elif decision == "decline" and fields.get("reason_code") in DECLINE_CODES:
            args = {"fact_id": fact_id, "reason": fields["reason_code"]}
        else:
            return page(
                s,
                "message.html",
                400,
                title="Choose a decision",
                text="Approve (optionally with a lower amount in dollars, such as 50 or "
                "50.00), or decline with a reason.",
            )
        # Written before the attempt (C-33), so it records the attempt, not the outcome.
        log(s, f"receipt decision: {decision}", case_id=item.case_id, args=args)
        try:
            if decision == "approve":
                deps.receipts.approve(fact_id, s.staff_id, amount_cents=amount_cents)
            else:
                deps.receipts.decline(fact_id, s.staff_id, fields["reason_code"])
        except ValueError as exc:  # intake refused: over a cap, a copy already paid, decided
            refused = str(exc)[:200]
            log(
                s,
                "receipt decision refused",
                case_id=item.case_id,
                args={**args, "refused": refused},
            )
            return page(
                s,
                "message.html",
                409,
                title="Receipt not changed",
                text=f"The receipt desk refused this decision: {refused}.",
            )
        return RedirectResponse(f"/cases/{item.case_id}", status_code=303)

    # --- approvals (C-12, C-35, C-18) --------------------------------------------------------

    @app.get("/approvals")
    def approvals(request: Request) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        if not s.supervisor:
            return not_found(s)
        log(s, "viewed approval queue")
        return page(s, "approvals.html", items=_approval_rows())

    def _approval_rows() -> list[dict]:
        rows = []
        for item in sorted(deps.d5.items.values(), key=lambda i: i.filed_at):
            if item.item_id in deps.d5.decisions:
                continue
            try:
                case = deps.booking.get_case(item.case_id)
            except LookupError:
                continue
            booking = deps.booking.get_booking(case.pnr)
            facts = deps.facts.all_facts_for_display(item.case_id) if deps.facts else []
            pending = deps.booking.preview(item.case_id)
            rows.append(
                {
                    "item": item,
                    "case": case,
                    "disrupted": deps.booking.disrupted_segment(item.case_id),
                    "ledger": deps.booking.ledger(item.case_id),
                    "labels": KIND_LABELS,
                    "total": case.total_issued_cents,
                    "cap": CASE_CAP_CENTS,
                    "pending": pending,
                    "at_most": case.total_issued_cents + sum(d.amount_cents for d in pending),
                    "facts": facts,
                    "reason": mask_text(item.reason, **_pii(booking)),
                }
            )
        return rows

    @app.post("/approvals/{item_id}")
    async def decide(request: Request, item_id: str) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        fields = await form(request, s)
        if fields is None:
            return forbidden()
        if not s.supervisor or item_id not in deps.d5.items:
            return not_found(s)
        try:
            decision = Decision(fields.get("decision", ""))
        except ValueError:
            return page(
                s, "message.html", 400, title="Choose a decision", text="Approve or reject."
            )
        item = deps.d5.items[item_id]
        log(
            s,
            f"approval decision: {decision.value}",
            case_id=item.case_id,
            args={"item_id": item_id},
        )
        try:
            deps.d5.decide(item_id, decision, decided_by=s.staff_id)  # from the session (C-18)
        except LookupError:
            return page(
                s,
                "message.html",
                409,
                title="Already decided",
                text="Someone has already decided this item.",
            )
        return RedirectResponse("/approvals", status_code=303)

    # --- kill switch (C-22) ------------------------------------------------------------------

    @app.get("/kill")
    def kill_page(request: Request) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        if not s.supervisor:
            return not_found(s)
        return page(s, "kill.html")

    @app.post("/kill")
    async def kill(request: Request) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        fields = await form(request, s)
        if fields is None:
            return forbidden()
        if not s.supervisor:
            return not_found(s)
        engage = fields.get("engage") == "1"
        reason = " ".join(fields.get("reason", "").split())[:300]
        if len(reason) < MIN_REASON:
            return page(
                s,
                "message.html",
                400,
                title="Reason needed",
                text="Give a reason of at least 10 characters.",
            )
        log(s, "kill switch " + ("ENGAGED" if engage else "released"), args={"reason": reason})
        deps.d5.set_kill_switch(engage, changed_by=s.staff_id, reason=reason)
        return RedirectResponse("/kill", status_code=303)

    # --- audit view (C-24, C-36) -------------------------------------------------------------

    @app.get("/audit")
    def audit_view(request: Request) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        show = s.supervisor and s.unmasked_audit_until > clock()
        log(s, "viewed audit log" + (" (PII shown)" if show else " (PII masked)"))
        events = list(deps.audit.events())
        if not s.supervisor:
            events = [e for e in events if e.case_id and assignments.get(e.case_id) == s.staff_id]
        all_pii = _all_pii()
        rows = []
        for e in reversed(events[-300:]):
            args = json.dumps(e.args, sort_keys=True, default=str) if e.args else ""
            detail = e.detail or ""
            if not show:
                args, detail = mask_text(args, **all_pii), mask_text(detail, **all_pii)
            rows.append({"e": e, "args": args, "detail": detail})
        verify = getattr(deps.audit, "verify", None)
        return page(
            s, "audit.html", rows=rows, show_pii=show, chain_ok=verify() if verify else None
        )

    @app.post("/audit/unmask")
    async def audit_unmask(request: Request) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        fields = await form(request, s)
        if fields is None:
            return forbidden()
        if not s.supervisor:
            return not_found(s)
        reason = " ".join(fields.get("reason", "").split())[:200]
        if len(reason) < MIN_REASON:
            return page(
                s,
                "message.html",
                400,
                title="Reason needed",
                text="Give a reason of at least 10 characters.",
            )
        log(s, "unmasked the audit view", args={"reason": reason})
        s.unmasked_audit_until = clock() + UNMASK_TTL
        return RedirectResponse("/audit", status_code=303)

    # --- flight-ops events held for confirmation (C-21) --------------------------------------

    @app.get("/ops")
    def ops_page(request: Request) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        held = deps.ops.held() if deps.ops else []
        return page(s, "ops.html", held=held)

    @app.post("/ops/{event_id}")
    async def ops_decide(request: Request, event_id: str) -> Response:
        s = current(request)
        if s is None:
            return login_redirect()
        fields = await form(request, s)
        if fields is None:
            return forbidden()
        if deps.ops is None or event_id not in {h.event.event_id for h in deps.ops.held()}:
            return not_found(s)
        action = fields.get("action")
        if action not in ("confirm", "discard"):
            return page(
                s, "message.html", 400, title="Choose an action", text="Confirm or discard."
            )
        log(s, f"flight-ops event {action}", args={"event_id": event_id})
        (deps.ops.confirm if action == "confirm" else deps.ops.discard)(event_id)
        return RedirectResponse("/ops", status_code=303)

    # --- helpers that need deps ---------------------------------------------------------------

    def _pii(booking: Booking) -> dict:
        return {
            "names": (booking.passenger_name,),
            "emails": (booking.email,),
            "pnrs": (booking.pnr,),
        }

    def _all_pii() -> dict:
        bookings = list(deps.booking.bookings.values())
        return {
            "names": tuple(b.passenger_name for b in bookings),
            "emails": tuple(b.email for b in bookings),
            "pnrs": tuple(b.pnr for b in bookings),
        }

    app.state.now = lambda: datetime.fromtimestamp(clock(), UTC)
    return app
