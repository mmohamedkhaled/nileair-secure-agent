"""Passenger web app (DFD process 1, svc-webapp): FastAPI with server-rendered pages. Owner: Khaled.

So far: login (C-13, C-37), modes and token minting (C-13, C-30), and guest sessions behind
a self-hosted challenge and per-IP limits (C-14). The chat, the sanitizer, rebook
confirmation and the entitlement panel follow in Tasks 8-9.

Every response carries strict security headers: no framing (C-32), no caching, no
referrer, and a CSP that allows no script at all. The one exception is the guest challenge
page, which may load our own /static/pow.js and nothing else (DD-62). Templates are Jinja2
with autoescape on, so passenger input is always escaped.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader

from contracts.token import Mode
from webapp.bookings import BookingDirectory
from webapp.eligibility import EligibilityChecker
from webapp.guest import GuestGate
from webapp.login import LoginService, VerifyOutcome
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
    secure_cookies: bool = True,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)  # no API explorer

    def set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
        response.set_cookie(
            name, value, max_age=max_age, httponly=True, samesite="strict", secure=secure_cookies
        )

    @app.middleware("http")
    async def headers_and_device(request: Request, call_next):
        device = request.cookies.get(DEVICE_COOKIE)
        request.state.device = device or new_id()
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        if request.method == "GET" and request.url.path == "/guest":
            response.headers["Content-Security-Policy"] = GUEST_PAGE_CSP
        if device is None:  # every browser gets a random device ID for the backoff (C-37)
            set_cookie(response, DEVICE_COOKIE, request.state.device, 365 * 24 * 60 * 60)
        return response

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def start_session(session: Session) -> Response:
        response = RedirectResponse("/chat", status_code=303)
        set_cookie(response, SESSION_COOKIE, session.session_id, SESSION_TTL_SECONDS)
        return response

    @app.get("/")
    def home() -> Response:
        return RedirectResponse("/login", status_code=303)

    # --- login (C-13, C-37) ---------------------------------------------------------------

    @app.get("/login")
    def login_page() -> Response:
        return render("login.html", fallback=FALLBACK)

    @app.post("/login/code")
    def request_code(request: Request, pnr: str = Form(max_length=20)) -> Response:
        login.request_code(pnr, client_ip(request))  # same answer whatever happened
        return render(
            "code.html", pnr=pnr.strip().upper()[:6], message=CODE_SENT, fallback=FALLBACK
        )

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
        return render(
            "code.html", status, pnr=pnr.strip().upper()[:6], error=message, fallback=FALLBACK
        )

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

    # --- guest sessions (C-14) ------------------------------------------------------------

    @app.get("/guest")
    def guest_page() -> Response:
        return render(
            "guest.html",
            challenge=guest_gate.new_challenge(),
            bits=guest_gate.bits,
            fallback=FALLBACK,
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
            return render(
                "guest.html",
                400,
                challenge=guest_gate.new_challenge(),
                bits=guest_gate.bits,
                error=GUEST_CHECK_FAILED,
                fallback=FALLBACK,
            )
        if not guest_gate.allow_new_session(client_ip(request)):
            return render("login.html", 429, error=GUEST_LIMIT, fallback=FALLBACK)
        session = sessions.create(
            mode=Mode.QA,
            guest=True,
            mint=lambda sid: minter.mint(session_id=sid, mode=Mode.QA),
        )
        return start_session(session)

    # --- chat (Task 8) --------------------------------------------------------------------

    @app.get("/chat")
    def chat(request: Request) -> Response:
        session = sessions.get(request.cookies.get(SESSION_COOKIE))
        if session is None:
            return RedirectResponse("/login", status_code=303)
        return render("chat.html", action_mode=session.mode is Mode.ACTION)

    return app
