"""Passenger web app (DFD process 1, svc-webapp): FastAPI with server-rendered pages. Owner: Khaled.

So far: login (C-13, C-37), modes and token minting (C-13, C-30), guest sessions behind a
self-hosted challenge (C-14), and the chat with its reply sanitizer (C-9). Rebook
confirmation and the entitlement panel follow in Task 9.

Every response carries strict security headers: no framing (C-32), no caching, no
referrer, and a CSP that allows no script at all. The one exception is the guest challenge
page, which may load our own /static/pow.js and nothing else (DD-62). Templates are Jinja2
with autoescape on, and nothing is ever marked as safe HTML. Every POST needs a valid
anti-forgery token (C-32, DD-73).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from harness.loop import Harness, StopReason, known_values
from jinja2 import Environment, FileSystemLoader

from contracts.token import Mode
from webapp.bookings import BookingDirectory
from webapp.csrf import FIELD as CSRF_FIELD
from webapp.csrf import Csrf
from webapp.eligibility import EligibilityChecker
from webapp.guest import GuestGate
from webapp.login import LoginService, VerifyOutcome
from webapp.ratelimit import TurnLimiter, TurnRefusal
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
TURN_REFUSALS = {
    TurnRefusal.TOO_LONG: "Your message is too long. Please keep it under 1,000 characters.",
    TurnRefusal.TOO_FAST: "Please wait a few seconds before sending another message.",
    TurnRefusal.TOO_MANY: "You've sent a lot of messages. Please try again later.",
}

_HERE = Path(__file__).parent
_templates = Environment(loader=FileSystemLoader(_HERE / "templates"), autoescape=True)
POW_JS = (_HERE / "static" / "pow.js").read_text(encoding="utf-8")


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
    turns: TurnLimiter | None = None,
    secure_cookies: bool = True,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)  # no API explorer
    csrf = Csrf()
    turns = turns or TurnLimiter()

    def set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
        response.set_cookie(
            name, value, max_age=max_age, httponly=True, samesite="strict", secure=secure_cookies
        )

    @app.middleware("http")
    async def headers_device_and_csrf(request: Request, call_next):
        device = request.cookies.get(DEVICE_COOKIE)
        request.state.device = device or new_id()
        if request.method == "POST":
            # Read the raw body (Starlette replays it to the route) and pick out the token.
            fields = parse_qs((await request.body()).decode("utf-8", "replace"))
            token = (fields.get(CSRF_FIELD) or [None])[0]
            # Only a real device cookie counts: a cross-site POST arrives without one.
            if not csrf.valid(device, token):
                response: Response = render("error.html", 403, message=FORBIDDEN)
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        if request.method == "GET" and request.url.path == "/guest":
            response.headers["Content-Security-Policy"] = GUEST_PAGE_CSP
        if device is None:  # every browser gets a random device ID (C-37, C-32)
            set_cookie(response, DEVICE_COOKIE, request.state.device, 365 * 24 * 60 * 60)
        return response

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
        return page(
            request,
            "chat.html",
            status_code,
            turns=turns_shown,
            action_mode=session.mode is Mode.ACTION,
            notice=notice,
        )

    @app.get("/chat")
    def chat(request: Request) -> Response:
        session = current(request)
        if session is None:
            return RedirectResponse("/login", status_code=303)
        return chat_page(request, session)

    @app.post("/chat")
    def send(request: Request, message: str = Form(max_length=4000)) -> Response:
        session = current(request)
        if session is None:
            return RedirectResponse("/login", status_code=303)
        check = turns.check(session.session_id, message)
        if not check.ok:
            return chat_page(request, session, 429, notice=TURN_REFUSALS[check.refusal])
        result = harness.run_turn(session.for_harness(), message, session.token)
        if result.stop_reason is StopReason.ALREADY_STOPPED:
            return chat_page(request, session, notice=result.text)
        return RedirectResponse("/chat", status_code=303)  # post/redirect/get

    # --- static help pages (the only pages agent replies may link to) ---------------------

    @app.get("/help/{slug}")
    def help_page(request: Request, slug: str) -> Response:
        path = f"/help/{slug}"
        if path not in HELP_PAGES:
            return render("error.html", 404, message="Page not found.")
        return page(request, "help.html", title=HELP_PAGES[path], slug=slug)

    return app
