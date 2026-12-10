"""Passenger web app (DFD process 1, svc-webapp): FastAPI with server-rendered pages. Owner: Khaled.

Login (C-13, C-37), modes and token minting (C-13, C-30), guest sessions behind a
self-hosted challenge (C-14), the chat with its reply sanitizer (C-9), rebook
confirmation (C-17, C-32) and the entitlement panel (C-2).

Every response carries strict security headers: no framing (C-32), no caching, no
referrer, and a CSP that allows no script at all. The one exception is the guest challenge
page, which may load our own /static/pow.js and nothing else (DD-62), and the chat page, which may
run our own /static/chat.js and talk to our own origin (DD-62, amended). Templates are Jinja2
with autoescape on, and nothing is ever marked as safe HTML. Every POST needs a valid
anti-forgery token (C-32, DD-73).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader

from contracts.token import Mode
from harness.loop import Harness, StopReason, known_values
from intake.limits import MAX_UPLOAD_BYTES
from intake.models import UploadStatus
from webapp.bookings import BookingDirectory
from webapp.core_adapters import RebookConfirmations, VoucherLedger
from webapp.csrf import FIELD as CSRF_FIELD
from webapp.csrf import Csrf
from webapp.eligibility import EligibilityChecker
from webapp.guest import GuestGate
from webapp.login import LoginService, VerifyOutcome
from webapp.ratelimit import TurnLimiter, TurnRefusal
from webapp.rebooking import options_from
from webapp.receipts import (
    MAX_RECEIPT_BODY_BYTES,
    RECEIPT_MESSAGES,
    RECEIPTS_PATH,
    DisruptionWindows,
    ReceiptIntake,
    receipt_notice,
)
from webapp.sanitize import HELP_PAGES, sanitize_reply
from webapp.sessions import (
    DEVICE_COOKIE,
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    Session,
    SessionStore,
    new_id,
)
from webapp.tokens import TokenMinter

_BASE_CSP = (
    "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": _BASE_CSP,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
GUEST_PAGE_CSP = _BASE_CSP + "; script-src 'self'"  # our own pow.js only, no inline script
# The chat page may run our own chat.js and talk to our own origin, nothing else: still no inline
# script, no eval, no other host (DD-62, amended).
CHAT_PAGE_CSP = GUEST_PAGE_CSP + "; connect-src 'self'"

# Request size (DD-99). The largest form is the chat message (4,000 characters at most,
# about 12 KB once URL-encoded), so 16 KB is ample. Larger bodies are refused unread.
MAX_BODY_BYTES = 16 * 1024
MAX_FORM_FIELDS = 20
# Device IDs look exactly like the ones new_id() makes (DD-102); anything else is replaced.
_DEVICE_ID = re.compile(r"^[A-Za-z0-9_-]{43}$")

logger = logging.getLogger(__name__)

CODE_SENT = (
    "If that booking reference exists, we've sent a login code to the email on the booking. "
    "It expires in 10 minutes."
)
CODE_FAILED = (
    "That code didn't work. Use the code in the latest email from NileAir, or ask for a new one."
)
WAIT = "Too many attempts from this device. Please wait {seconds} seconds and try again."
FALLBACK = (
    "Can't log in? NileAir customer-service staff can help you at any NileAir desk, and you "
    "can still ask policy questions without logging in."
)
GUEST_CHECK_FAILED = "The browser check didn't complete. Please try again."
GUEST_LIMIT = (
    "Too many guest sessions from your network. Log in with your booking reference, or try "
    "again later."
)
FORBIDDEN = "This form has expired. Please go back, reload the page and try again."
TOO_LARGE = "That request was too large."
SERVER_ERROR = "Something went wrong on our side. Please try again, or ask NileAir staff."
LOGIN_NEEDED = "Please log in with your booking reference to confirm a rebooking."
NOT_AN_OPTION = (
    "That flight isn't one of the options found for you. Please choose from the list in the chat."
)
CONFIRM_FAILED = "We couldn't record your confirmation. Please try again, or ask NileAir staff."
AUTO_TURN = "I have confirmed flight {flight} on the page. Please complete my rebooking."
VOUCHER_KINDS = {
    "partner_hotel": "Partner hotel voucher",
    "partner_meal": "Meal voucher",
    "travel_credit": "Travel credit",
}
TURN_REFUSALS = {
    TurnRefusal.TOO_LONG: "Your message is too long. Please keep it under 1,000 characters.",
    TurnRefusal.TOO_FAST: "Please wait a few seconds before sending another message.",
    TurnRefusal.TOO_MANY: "You've sent a lot of messages. Please try again later.",
}

_HERE = Path(__file__).parent
_templates = Environment(loader=FileSystemLoader(_HERE / "templates"), autoescape=True)
POW_JS = (_HERE / "static" / "pow.js").read_text(encoding="utf-8")
STYLE_CSS = (_HERE / "static" / "style.css").read_text(encoding="utf-8")
CHAT_JS = (_HERE / "static" / "chat.js").read_text(encoding="utf-8")
IMAGES = {
    n: (_HERE / "static" / f"{n}.svg").read_text(encoding="utf-8") for n in ("plane", "skyline")
}


def money(cents: int) -> str:
    return f"${cents // 100:,}.{cents % 100:02d}"


def render(name: str, status_code: int = 200, **context: object) -> HTMLResponse:
    return HTMLResponse(_templates.get_template(name).render(**context), status_code=status_code)


def create_app(
    *,
    login: LoginService,
    sessions: SessionStore,
    bookings: BookingDirectory,
    eligibility: EligibilityChecker,
    minter: TokenMinter,
    guest_gate: GuestGate,
    harness: Harness,
    confirmations: RebookConfirmations,
    ledger: VoucherLedger,
    turns: TurnLimiter | None = None,
    secure_cookies: bool = True,
    receipts: ReceiptIntake | None = None,
    windows: DisruptionWindows | None = None,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)  # no API explorer
    csrf = Csrf()
    turns = turns or TurnLimiter()

    def set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
        response.set_cookie(
            name, value, max_age=max_age, httponly=True, samesite="strict", secure=secure_cookies
        )

    def secure(request: Request, response: Response) -> Response:
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        if request.method == "GET" and request.url.path == "/guest":
            response.headers["Content-Security-Policy"] = GUEST_PAGE_CSP
        elif request.method == "GET" and request.url.path == "/chat":
            response.headers["Content-Security-Policy"] = CHAT_PAGE_CSP
        return response

    @app.middleware("http")
    async def headers_device_and_csrf(request: Request, call_next):
        device = request.cookies.get(DEVICE_COOKIE)
        if device is not None and not _DEVICE_ID.fullmatch(device):
            device = None  # not one of ours: treated as a new browser
        request.state.device = device or new_id()
        if request.method == "POST":
            response: Response = await check_post(request, device) or await call_next(request)
        else:
            response = await call_next(request)
        secure(request, response)
        if device is None:  # every browser gets a random device ID (C-37, C-32)
            set_cookie(response, DEVICE_COOKIE, request.state.device, 365 * 24 * 60 * 60)
        return response

    async def check_post(request: Request, device: str | None) -> Response | None:
        """The refusal for a POST, or None if it may reach its route (C-32, DD-99).

        The cheap checks come first, so a refused request is never read into memory.
        """
        if device is None:  # a cross-site POST arrives without the SameSite=Strict cookie
            return render("error.html", 403, message=FORBIDDEN)
        # The receipt upload is the one multipart form: a larger limit for that route only, and
        # its token rides in the query string, since the multipart body isn't parsed here
        # (RG-01). Referrer-Policy is no-referrer, and the token only works with the device
        # cookie, which a cross-site request never carries.
        receipt_upload = request.url.path == RECEIPTS_PATH
        if receipt_upload:  # token and session first: 2 MB is never read for a stranger (I-6)
            if not csrf.valid(device, request.query_params.get(CSRF_FIELD)):
                return render("error.html", 403, message=FORBIDDEN)
            session = current(request)
            if session is None or session.mode is not Mode.ACTION or session.case_id is None:
                return render("error.html", 403, message=RECEIPT_MESSAGES["login_needed"])
        limit = MAX_RECEIPT_BODY_BYTES if receipt_upload else MAX_BODY_BYTES
        length = request.headers.get("content-length", "")
        if not length.isdigit():  # browsers always send it for forms; chunked is refused
            return render("error.html", 411, message=TOO_LARGE)
        if int(length) > limit:
            return render("error.html", 413, message=TOO_LARGE)
        body = await request.body()  # Starlette replays it to the route
        if len(body) > limit:
            return render("error.html", 413, message=TOO_LARGE)
        if receipt_upload:
            return None  # checked above, before the body was read
        try:
            fields = parse_qs(body.decode("utf-8", "replace"), max_num_fields=MAX_FORM_FIELDS)
        except ValueError:  # more fields than any of our forms has
            return render("error.html", 403, message=FORBIDDEN)
        token = (fields.get(CSRF_FIELD) or [None])[0]
        if not csrf.valid(device, token):
            return render("error.html", 403, message=FORBIDDEN)
        return None

    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception) -> Response:
        """An unexpected error: a plain page with the same headers as every other (DD-104)."""
        logger.error("unhandled error: %s", type(exc).__name__)  # no message: it may hold data
        return secure(request, render("error.html", 500, message=SERVER_ERROR))

    def page(request: Request, name: str, status_code: int = 200, **context: object) -> Response:
        """Render a template with this device's anti-forgery token for its forms."""
        return render(
            name,
            status_code,
            csrf_token=csrf.token(request.state.device),
            fallback=FALLBACK,
            **context,
        )

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def current(request: Request) -> Session | None:
        return sessions.get(request.cookies.get(SESSION_COOKIE))

    def start_session(session: Session) -> Response:
        response = RedirectResponse("/chat", status_code=303)
        set_cookie(response, SESSION_COOKIE, session.session_id, SESSION_TTL_SECONDS)
        return response

    @app.get("/")
    def home() -> Response:
        return RedirectResponse("/login", status_code=303)

    # --- login (C-13, C-37) ---------------------------------------------------------------

    @app.get("/login")
    def login_page(request: Request) -> Response:
        return page(request, "login.html")

    @app.post("/login/code")
    def request_code(request: Request, pnr: str = Form(max_length=20)) -> Response:
        login.request_code(pnr, client_ip(request))  # same answer whatever happened
        return page(request, "code.html", pnr=pnr.strip().upper()[:6], message=CODE_SENT)

    @app.post("/login/verify")
    def verify(
        request: Request, pnr: str = Form(max_length=20), code: str = Form(max_length=20)
    ) -> Response:
        result = login.verify(pnr, code, request.state.device, client_ip(request))
        if result.outcome is VerifyOutcome.OK and result.pnr:
            return start_session(logged_in_session(result.pnr))
        if result.outcome is VerifyOutcome.WAIT:
            message, status = WAIT.format(seconds=result.retry_after), 429
        else:
            message, status = CODE_FAILED, 401
        return page(request, "code.html", status, pnr=pnr.strip().upper()[:6], error=message)

    def logged_in_session(pnr: str) -> Session:
        """Code, not the model, sets the mode: action only if K3 says eligible (C-13)."""
        check = eligibility.check(pnr)
        mode = Mode.ACTION if check.eligible and check.case_id else Mode.QA
        case_id = check.case_id if mode is Mode.ACTION else None
        contact = bookings.lookup(pnr)
        return sessions.create(
            mode=mode,
            guest=False,
            pnr=pnr,
            case_id=case_id,
            passenger_name=contact.passenger_name if contact else None,
            mint=lambda sid: minter.mint(session_id=sid, mode=mode, case_id=case_id, pnr=pnr),
        )

    @app.post("/logout")
    def logout(request: Request) -> Response:
        session = current(request)
        if session is not None:
            sessions.end(session.session_id)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(SESSION_COOKIE)
        return response

    # --- guest sessions (C-14) ------------------------------------------------------------

    @app.get("/guest")
    def guest_page(request: Request) -> Response:
        return page(
            request, "guest.html", challenge=guest_gate.new_challenge(), bits=guest_gate.bits
        )

    @app.get("/static/pow.js")
    def pow_script() -> Response:
        return Response(POW_JS, media_type="text/javascript")

    @app.get("/static/chat.js")
    def chat_script() -> Response:
        return Response(CHAT_JS, media_type="text/javascript")

    @app.get("/static/style.css")
    def stylesheet() -> Response:
        return Response(STYLE_CSS, media_type="text/css")

    @app.get("/static/{name}.svg")
    def image(name: str) -> Response:
        if (
            name not in IMAGES
        ):  # only the two files we ship; no path from the request reaches the disk
            return Response(status_code=404)
        return Response(IMAGES[name], media_type="image/svg+xml")

    @app.post("/guest")
    def start_guest(
        request: Request, challenge: str = Form(max_length=200), counter: str = Form(max_length=20)
    ) -> Response:
        # Check the puzzle first, so the per-IP allowance is spent only on solved challenges.
        if not guest_gate.check_solution(challenge, counter):
            return page(
                request,
                "guest.html",
                400,
                challenge=guest_gate.new_challenge(),
                bits=guest_gate.bits,
                error=GUEST_CHECK_FAILED,
            )
        if not guest_gate.allow_new_session(client_ip(request)):
            return page(request, "login.html", 429, error=GUEST_LIMIT)
        session = sessions.create(
            mode=Mode.QA, guest=True, mint=lambda sid: minter.mint(session_id=sid, mode=Mode.QA)
        )
        return start_session(session)

    # --- chat (C-9, C-14) -----------------------------------------------------------------

    def chat_page(
        request: Request, session: Session, status_code: int = 200, notice: str | None = None
    ) -> Response:
        view = session.for_harness()
        known = known_values(view)  # the PNR and name are redacted from replies too
        turns_shown = [
            {
                "passenger": turn.passenger_text.split("\n"),
                "agent": sanitize_reply(turn.agent_text, known),  # C-9, every time it is shown
            }
            for turn in harness.memory.history(view.memory_key)
        ]
        action = session.mode is Mode.ACTION and session.case_id is not None
        return page(
            request,
            "chat.html",
            status_code,
            turns=turns_shown,
            action_mode=action,
            notice=notice,
            options=session.flight_options if action else (),
            entitlements=entitlement_panel(session.case_id) if action else None,
            receipts_enabled=receipts is not None and windows is not None,
        )

    def entitlement_panel(case_id: str) -> dict[str, object]:
        """C-2: read from the voucher ledger through K3, never from agent text."""
        lines = ledger.vouchers_for(case_id)
        return {
            "lines": [
                {
                    "kind": VOUCHER_KINDS.get(v.kind.value, v.kind.value),
                    "amount": money(v.amount_cents),
                }
                for v in lines
            ],
            "total": money(sum(v.amount_cents for v in lines)),
        }

    @app.get("/chat")
    def chat(request: Request) -> Response:
        session = current(request)
        if session is None:
            return RedirectResponse("/login", status_code=303)
        return chat_page(request, session)

    @app.post("/chat")
    def send(
        request: Request,
        message: str = Form(max_length=4000),
        email_me: str | None = Form(default=None, max_length=5),
    ) -> Response:
        session = current(request)
        if session is None:
            return RedirectResponse("/login", status_code=303)
        check = turns.check(session.session_id, message)
        if not check.ok:
            return chat_page(request, session, 429, notice=TURN_REFUSALS[check.refusal])
        if email_me and session.mode is Mode.ACTION and not session.email_ok:
            # The passenger asked for an email on the page: only now may the agent send one.
            session.email_ok = True
            session.token = minter.mint(
                session_id=session.session_id,
                mode=session.mode,
                case_id=session.case_id,
                pnr=session.pnr,
                email_ok=True,
            )
            logger.info("email requested on the page")
        return run_and_show(request, session, message)

    def run_and_show(request: Request, session: Session, message: str) -> Response:
        result = harness.run_turn(session.for_harness(), message, session.token)
        options = options_from(result.tool_outcomes)
        if options is not None:  # a new search replaces the previous options
            session.flight_options = options
        if result.stop_reason in (StopReason.ALREADY_STOPPED, StopReason.STILL_ANSWERING):
            return chat_page(request, session, notice=result.text)
        return RedirectResponse("/chat", status_code=303)  # post/redirect/get

    # --- rebook confirmation (C-17 click half, C-32) ----------------------------------------

    @app.post("/rebook/confirm")
    def confirm_rebooking(request: Request, flight_id: str = Form(max_length=20)) -> Response:
        session = current(request)
        if session is None or session.mode is not Mode.ACTION or session.case_id is None:
            return render("error.html", 403, message=LOGIN_NEEDED)
        chosen = next((o for o in session.flight_options if o.flight_id == flight_id), None)
        if chosen is None:  # not a flight the gateway returned in this session
            return chat_page(request, session, 400, notice=NOT_AN_OPTION)
        try:
            confirmations.record(session.case_id, chosen.flight_id, session.session_id)
        except Exception:
            return chat_page(request, session, 502, notice=CONFIRM_FAILED)
        session.flight_options = ()  # one confirmation per search
        # Tell the agent in fixed, code-written words; the flight comes from the trusted option.
        return run_and_show(request, session, AUTO_TURN.format(flight=chosen.flight_number))

    # --- receipt upload (RG-01; intake does the rest) -------------------------------------

    @app.post(RECEIPTS_PATH)
    def upload_receipt(request: Request, receipt: Annotated[UploadFile, File()]) -> Response:
        """The case and window come from this session and K3, never from the form."""
        session = current(request)
        if (
            receipts is None
            or windows is None
            or session is None
            or session.mode is not Mode.ACTION
            or session.case_id is None
            or session.pnr is None
        ):
            return render("error.html", 403, message=RECEIPT_MESSAGES["login_needed"])
        window = windows.window_for(session.pnr)
        if window is None:
            return chat_page(request, session, 503, notice=RECEIPT_MESSAGES["unavailable"])
        content = receipt.file.read(MAX_UPLOAD_BYTES + 1)  # intake refuses anything larger
        outcome = receipts.submit_receipt(
            session.case_id, window, content, known_values(session.for_harness())
        )
        status = 400 if outcome.status is UploadStatus.REJECTED else 200
        return chat_page(request, session, status, notice=receipt_notice(outcome))

    # --- static help pages (the only pages agent replies may link to) ---------------------

    @app.get("/help/{slug}")
    def help_page(request: Request, slug: str) -> Response:
        path = f"/help/{slug}"
        if path not in HELP_PAGES:
            return render("error.html", 404, message="Page not found.")
        return page(request, "help.html", title=HELP_PAGES[path], slug=slug)

    return app
