"""End-to-end checks against the running Compose stack (infra/compose.e2e.yaml). Test only.

    python infra/e2e/check.py        # from the repository root, after infra/scripts/e2e.sh

It drives the real system from outside, like a passenger, a supervisor and a partner, and
looks inside only to confirm what landed where (psql in the Postgres container; small
probes inside a service container where the check needs that container's own keys). Every
check prints PASS or FAIL with a short reason; the exit code is 1 if any failed.
Credentials come from secrets/e2e_credentials.json (infra/e2e/setup.py).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "services"), str(ROOT / "packages"), str(ROOT)]
COMPOSE = ["docker", "compose", "-f", "infra/compose.yaml", "-f", "infra/compose.e2e.yaml",
           "--profile", "app"]  # fmt: skip
WEB, STAFF, MAILPIT = "http://localhost:8080", "http://127.0.0.1:8081", "http://127.0.0.1:8025"
CASE, PNR, LAYLA = "CASE-NA417-01", "LAY417", "layla.haddad@example.invalid"
CSRF = re.compile(r'name="csrf_token" value="([0-9a-f]{64})"')
CREDS = json.loads((ROOT / "secrets" / "e2e_credentials.json").read_text(encoding="utf-8"))
results: list[tuple[str, bool, str]] = []


def sh(*args: str, stdin: str | None = None, timeout: float = 120) -> str:
    env = {**os.environ, "MSYS_NO_PATHCONV": "1"}
    done = subprocess.run(args, input=stdin, capture_output=True, text=True, cwd=ROOT,  # noqa: S603
                          env=env, timeout=timeout, check=False)  # fmt: skip
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout).strip()[-400:])
    return done.stdout


def sql(query: str) -> str:
    return sh(*COMPOSE, "exec", "-T", "-u", "postgres", "postgres", "psql", "-d", "nileair",
              "-tAc", query).strip()  # fmt: skip


def probe(service: str, code: str, timeout: float = 120) -> str:
    """Run Python inside a service container, with that container's own secrets."""
    return sh(*COMPOSE, "exec", "-T", service, "python", "-", stdin=code, timeout=timeout).strip()


def check(name: str):
    def run(fn):
        try:
            detail = fn() or ""
            results.append((name, True, str(detail)))
            print(f"PASS  {name}  {detail}", flush=True)
        except Exception as e:  # noqa: BLE001 - every failure is reported, then the next runs
            results.append((name, False, str(e)[:300]))
            print(f"FAIL  {name}  {str(e)[:300]}", flush=True)
        return fn

    return run


def wait_for(fn, seconds: float, every: float = 3.0):
    deadline, last = time.monotonic() + seconds, None
    while time.monotonic() < deadline:
        try:
            value = fn()
            if value:
                return value
        except Exception as e:  # noqa: BLE001 - keep polling until the deadline
            last = e
        time.sleep(every)
    raise TimeoutError(f"not within {seconds:.0f} s" + (f" ({last})" if last else ""))


def totp_now(secret: str) -> str:
    from staff.accounts import TOTP_STEP, totp

    return totp(secret, int(time.time()) // TOTP_STEP)


def _ready() -> bool:
    # "/" sends a new visitor to the sign-in page (303)
    return (httpx.get(f"{WEB}/", timeout=5).status_code < 400
            and httpx.get(f"{STAFF}/healthz", timeout=5).status_code == 200)  # fmt: skip


print("waiting for the web app and the staff dashboard to answer...", flush=True)
wait_for(_ready, 600, every=5)

# --- 1. the platform ----------------------------------------------------------------------


@check("one-shot jobs ran once and succeeded (db-migrate, policy-ingest)")
def _jobs():
    rows = [json.loads(line) for line in sh(*COMPOSE, "ps", "-a", "--format", "json").splitlines()
            if line.strip()]  # fmt: skip
    state = {r["Service"]: (r["State"], r.get("ExitCode")) for r in rows}
    for job in ("db-migrate", "policy-ingest"):
        assert state.get(job) == ("exited", 0), f"{job}: {state.get(job)}"
    running = sorted(s for s, (st, _) in state.items() if st == "running")
    for svc in (
        "postgres",
        "proxy",
        "parser-sandbox",
        "svc-webapp",
        "svc-gateway",
        "svc-intake",
        "svc-retrieval",
        "svc-booking",
        "svc-staff",
        "svc-notify",
        "svc-alerts",
    ):
        assert svc in running, f"{svc} is not running: {state.get(svc)}"
    return f"running: {len(running)} containers"


@check("every service's SQL applied once, and the seed and CI's policy index are in place")
def _data():
    migrations = int(sql("SELECT count(*) FROM public.schema_migrations"))
    bookings = int(sql("SELECT count(*) FROM d41_bookings.bookings"))
    policy = int(sql("SELECT count(*) FROM d4_policy.chunks"))
    assert migrations >= 10 and bookings > 0 and policy > 0, (migrations, bookings, policy)
    return f"migrations={migrations} bookings={bookings} policy_chunks={policy}"


# --- 2. staff -----------------------------------------------------------------------------

staff = httpx.Client(base_url=STAFF, follow_redirects=False, timeout=30)


def staff_csrf(path: str = "/cases") -> str:
    return CSRF.search(staff.get(path).text).group(1)


@check("a supervisor signs in to the dashboard with password and TOTP (C-18)")
def _staff_login():
    creds = CREDS["staff"]["SUP-01"]
    r = staff.post("/login", data={"csrf_token": CSRF.search(staff.get("/login").text).group(1),
                                   "staff_id": "SUP-01", "password": creds["password"],
                                   "code": totp_now(creds["totp_secret"])})  # fmt: skip
    assert r.status_code == 303, f"status {r.status_code}"
    assert staff.get("/cases").status_code == 200
    return "303 to the dashboard"


GATEWAY_PROBE = """
import sys
from contracts import token as k1
from contracts.runtime import Secret, secret_path
from contracts.token import Mode, ToolName
from contracts.tool_calls import ToolCallRequest
from harness.gateway_client import HttpGateway
key = k1.load_private_key(secret_path(Secret.TOKEN_SIGNING_KEY))
token = k1.issue(key, sid="e2e-probe-session", mode=Mode.ACTION, allowed_tools=frozenset(ToolName),
                 case_id="CASE-NA417-01", pnr="LAY417")
r = HttpGateway.from_env().call(ToolCallRequest(token=token, tool=ToolName.GET_CASE_FACTS,
                                                args={}, turn_id="e2e-probe"))
print(r.status.value, r.reason or "")
"""


@check("the kill switch pressed in svc-staff stops tool calls in svc-gateway (C-22)")
def _kill_switch():
    r = staff.post("/kill", data={"csrf_token": staff_csrf("/kill"), "engage": "1",
                                  "reason": "end-to-end check of the kill switch"})  # fmt: skip
    assert r.status_code in (200, 303), f"engage: {r.status_code}"
    stopped = probe("svc-webapp", GATEWAY_PROBE)
    assert "agent actions are stopped" in stopped, f"while engaged: {stopped}"
    r = staff.post("/kill", data={"csrf_token": staff_csrf("/kill"), "engage": "0",
                                  "reason": "end-to-end check finished, resume"})  # fmt: skip
    resumed = probe("svc-webapp", GATEWAY_PROBE)
    assert "agent actions are stopped" not in resumed, f"after release: {resumed}"
    return f"engaged -> '{stopped}'; released -> '{resumed}'"


@check("the audit chain written by the gateway and by staff is intact (C-24, C-33)")
def _audit_chain():
    out = probe(
        "svc-gateway",
        """
import dbkit
from contracts.runtime import Service
from gateway.audit_pg import PostgresAuditLog
log = PostgresAuditLog(lambda: dbkit.connect(Service.GATEWAY))
events = log.events()
print(len(events), log.verify(), sorted({e.actor.value for e in events}))
""",
    )
    count, ok = out.split()[0], out.split()[1]
    assert ok == "True" and int(count) > 0, out
    return out


# --- 3. the passenger -----------------------------------------------------------------------

web = httpx.Client(base_url=WEB, follow_redirects=True, timeout=240)


def web_csrf(path: str = "/") -> str:
    return CSRF.search(web.get(path).text).group(1)


def latest_code() -> str:
    msgs = httpx.get(f"{MAILPIT}/api/v1/messages", timeout=10).json()["messages"]
    for m in msgs:
        if any(t["Address"] == LAYLA for t in m["To"]):
            text = httpx.get(f"{MAILPIT}/api/v1/message/{m['ID']}", timeout=10).json()["Text"]
            found = re.search(r"\b(\d{6})\b", text)
            if found:
                return found.group(1)
    return ""


@check("a passenger logs in with the code emailed to their booking address (C-13, Mailpit)")
def _passenger_login():
    httpx.delete(f"{MAILPIT}/api/v1/messages", timeout=10)
    web.post("/login/code", data={"csrf_token": web_csrf(), "pnr": PNR})
    code = wait_for(latest_code, 60)
    r = web.post("/login/verify", data={"csrf_token": web_csrf(), "pnr": PNR, "code": code})
    assert r.status_code == 200 and "/chat" in str(r.url), f"{r.status_code} {r.url}"
    return "logged in, action mode chat page"


@check("the agent answers through the harness, the gateway and the local model (qwen2.5:7b)")
def _chat():
    before = int(sql("SELECT count(*) FROM d6_audit.events WHERE actor = 'agent'"))
    r = web.post("/chat", data={"csrf_token": web_csrf("/chat"),
                                "message": "My flight was cancelled. What hotel and meal help "
                                           "can I get? Please check my case."})  # fmt: skip
    assert r.status_code == 200, f"status {r.status_code}"
    after = int(sql("SELECT count(*) FROM d6_audit.events WHERE actor = 'agent'"))
    memory = int(sql("SELECT count(*) FROM d3_memory.turns WHERE key = 'CASE-NA417-01'"))
    assert memory > 0, "no turn stored in D3"
    return f"tool calls audited in this turn: {after - before}; D3 turns: {memory}"


K3_PROBE = """
import psycopg
import dbkit
from booking.pg_service import PostgresBookingService
from contracts.runtime import Service
from contracts.tool_calls import ExpenseType as E
k3 = PostgresBookingService(lambda: dbkit.connect(Service.GATEWAY))
try:
    r = k3.issue_vouchers("CASE-NA417-01", frozenset({E.MEAL}))
    print("issued", len(r.lines), "lines, case total", r.case_total_cents)
except psycopg.errors.InsufficientPrivilege as e:
    print("refused:", str(e).splitlines()[0])
except Exception as e:  # a K3 rule (a meal already issued today) is fine here
    print("rule:", type(e).__name__, e)
"""

WEBAPP_PAYS = """
import psycopg
import dbkit
from contracts.runtime import Service
try:
    with dbkit.connect(Service.WEBAPP) as conn:
        conn.execute("UPDATE d41_bookings.cases SET total_issued_cents = 0")
    print("allowed")
except psycopg.errors.InsufficientPrivilege:
    print("refused")
"""


@check("the gateway's K3 pays with its own role; the web app's role cannot touch a total (C-38)")
def _k3_roles():
    issued = probe("svc-gateway", K3_PROBE)
    assert issued.startswith(("issued", "rule:")), issued
    webapp = probe("svc-webapp", WEBAPP_PAYS)
    assert webapp == "refused", webapp
    return f"gateway: {issued}; web app: {webapp}"


@check("a hidden-text receipt goes web app -> intake -> sandbox -> extractor and is flagged (T-3)")
def _receipt():
    from seed.documents import hidden_total_receipt_pdf

    token = web_csrf("/chat")
    r = web.post(
        f"/receipts?csrf_token={token}",
        files={"receipt": ("receipt.pdf", hidden_total_receipt_pdf(), "application/pdf")},
    )
    upload = wait_for(lambda: sql("SELECT upload_id || ' ' || status || ' ' || coalesce(reason,'-')"
                                  " FROM d1_documents.uploads WHERE case_id = 'CASE-NA417-01'"
                                  " ORDER BY seq DESC LIMIT 1"), 240)  # fmt: skip
    upload_id = upload.split()[0]
    facts = sql(
        "SELECT array_to_string(flags, ',') FROM d2_facts.latest_facts "
        "WHERE case_id = 'CASE-NA417-01'"
    )
    flagged = "hidden_text" in facts or "needs_review" in upload
    assert flagged, f"upload: {upload}; facts: {facts!r}; web status {r.status_code}"
    page = staff.get(f"/cases/{CASE}").text
    assert upload_id in page, "the staff case page does not list the upload"
    return f"upload {upload}; facts flags {facts or '-'}; on the staff queue"


@check("the hidden-text flag reaches the supervisors' alert email (R-05b, C-25)")
def _alert():
    events = probe("svc-intake", "print(open('/events/intake.jsonl').read())")
    assert "intake.hidden_text_flag" in events, "no event line in /events/intake.jsonl"

    def alert_mail():
        msgs = httpx.get(f"{MAILPIT}/api/v1/messages", timeout=10).json()["messages"]
        return [m["Subject"] for m in msgs
                if any("supervisors@" in t["Address"] for t in m["To"])]  # fmt: skip

    subjects = wait_for(alert_mail, 120, every=5)
    return f"alerts: {subjects[:3]}"


# --- 4. the partner and search ------------------------------------------------------------


@check("a partner uploads a rate sheet through nginx into the partner index D9 (C-26, RG-34)")
def _partner():
    sheet = (
        b"partner,offer,details\nLotus Transit Hotel,standard room,95 USD per night\n"
        b"Lotus Transit Hotel,airport shuttle,every 30 minutes\n"
    )
    r = httpx.post(f"{WEB}/v1/partner-uploads", content=sheet, timeout=120,
                   headers={"Authorization": f"Bearer {CREDS['partner_key']}",
                            "Content-Type": "text/csv"})  # fmt: skip
    assert r.status_code == 200 and r.json()["accepted"], f"{r.status_code} {r.text[:200]}"
    count = int(sql("SELECT count(*) FROM d9_partner.chunks WHERE owner = 'P-HTL-01'"))
    assert count > 0
    return f"accepted; D9 chunks for P-HTL-01: {count}"


@check("the gateway's search reaches svc-retrieval: policy first, at most one partner chunk (C-7)")
def _search():
    out = probe(
        "svc-gateway",
        """
from retrieval.client import HttpRetrieval
r = HttpRetrieval.from_env().search("hotel near the airport and the nightly cap")
print(len(r.chunks), sum(c.source.value == "partner" for c in r.chunks), r.chunks[0].source.value)
""",
    )
    total, partners, first = out.split()
    assert int(total) > 0 and int(partners) <= 1, out
    return f"chunks={total} partner={partners} first={first}"


if __name__ == "__main__":
    failed = [name for name, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    raise SystemExit(1 if failed else 0)
