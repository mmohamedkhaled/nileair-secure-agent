"""Passenger web app (DFD process 1, svc-webapp): FastAPI with server-rendered pages. Owner: Khaled.

Task 6 scope: the login flow (C-13, C-37). Chat, guest mode, token minting, the sanitizer,
rebook confirmation and the entitlement panel follow in Tasks 7-9.

Every response carries strict security headers: a CSP with no script at all, no framing
(C-32), no caching and no referrer. Templates are Jinja2 with autoescape on, so passenger
input is always escaped.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader

from webapp.login import LoginService, VerifyOutcome
from webapp.sessions import DEVICE_COOKIE, SESSION_COOKIE, SESSION_TTL_SECONDS, SessionStore, new_id

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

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

_templates = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=True
)


def render(name: str, status_code: int = 200, **context: object) -> HTMLResponse:
    return HTMLResponse(_templates.get_template(name).render(**context), status_code=status_code)


def create_app(login: LoginService, sessions: SessionStore, secure_cookies: bool = True) -> FastAPI:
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
        if device is None:  # every browser gets a random device ID for the backoff (C-37)
            set_cookie(response, DEVICE_COOKIE, request.state.device, 365 * 24 * 60 * 60)
        return response

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    @app.get("/")
    def home() -> Response:
        return RedirectResponse("/login", status_code=303)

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
        if result.outcome is VerifyOutcome.OK:
            session = sessions.create(result.pnr)
            response = RedirectResponse("/chat", status_code=303)
            set_cookie(response, SESSION_COOKIE, session.session_id, SESSION_TTL_SECONDS)
            return response
        if result.outcome is VerifyOutcome.WAIT:
            message, status = WAIT.format(seconds=result.retry_after), 429
        else:
            message, status = CODE_FAILED, 401
        return render(
            "code.html", status, pnr=pnr.strip().upper()[:6], error=message, fallback=FALLBACK
        )

    @app.get("/chat")
    def chat(request: Request) -> Response:
        session = sessions.get(request.cookies.get(SESSION_COOKIE))
        if session is None or session.pnr is None:
            return RedirectResponse("/login", status_code=303)
        return render("chat.html")  # placeholder until Task 8

    return app
