# Controls, verification and threat-model revision: booking, notifier, dashboard and ops feed (Mansour)

Scope: the booking and voucher service with the entitlement engine (4.3, K3), the notifier (4.4), the staff dashboard (5), the flight-ops simulator and the policy corpus. This page feeds report sections 1 (threat-model revision, half page), 2 (control implementation) and 3 (verification). The traceability-matrix rows are filled for these controls (list at the end).

Evidence: `pytest -q` on 7 Dec 2026, **658 passed**. My five verification tests run on the real K3 (`booking.service.BookingService`) behind Khalil's real gateway and MCP server, and on the real dashboard app, with in-process stores. They do not use Postgres, Mailpit or the Compose network yet; see "Not verified".

## 1. Threat-model revision (this slice)

### Diagram changes

| Flow or element | M1 | M2 | Why |
|---|---|---|---|
| D2 → 4.3 (new flow) | Receipt facts reach payment through the agent | 4.3 reads `payable_facts(case_id)` from D2 itself, read only | Keeps the gateway and the model out of the money path's input (RG-08). Needs `SELECT` on `d2_facts` for `svc_booking` (R-M4). |
| 4.3 → 4.4 | In-process call | HTTP to svc-notify with a caller key | Only svc-notify is on the `mail` network. The key stops other backend containers from sending email (R-M2). |
| Ops feed → 4.3 | "Signed events" | Ed25519 signature over a canonical form; at most 15 min lifetime; 60 s skew; replay set; more than 5 cancellations an hour held for staff | C-21 made concrete. The private key lives only in svc-opsfeed (R-M1). |
| 5 (dashboard) → D5, D6 | Writes decisions | Writes decisions, the kill switch and case assignments to D5; writes an audit row for **every** staff read, refusal and action to D6 | C-36 needs the reads logged, not only the actions. Needs INSERT on `d6_audit.events` for `svc_staff` (R-M4). |
| 4.3 → D4.2 | Ledger | Ledger rows carry `issued_by` (`agent` or a staff ID); view `daily_agent_totals` for svc-alerts | Staff vouchers count toward the $200 case cap; the daily cap counts agent vouchers only (R-07). |
| K3 exposure | Implied service | In process only, no HTTP endpoint | An open K3 endpoint would let any container call `issue_vouchers(approved=True)`. It goes on the network only with a service identity (R-M4). |

No trust boundary moved. The new D2 → 4.3 flow crosses no boundary that M1 did not already have between D2 and Process 4.

### Case-state machine (asked for by Khalil)

Written into the K3 docstring and enforced by `BookingService`:

```
OPEN --passenger click--> REBOOK_PENDING_CONFIRMATION   (back after 10 unused minutes)
OPEN | REBOOK_PENDING_CONFIRMATION | COMPENSATED --rebook--> REBOOKED      (once per case)
OPEN | REBOOKED | COMPENSATED --vouchers issued--> COMPENSATED
any open state --staff takes the case--> HANDED_OFF --staff closes--> CLOSED
```

A pending approval changes no state, so `AWAITING_APPROVAL` is never set. A handed-off case refuses the agent and accepts staff.

### New threat

**T-39 Ops-event flood used to hide one real cancellation** (Tampering and Denial of service; flight-ops boundary). An attacker who holds the ops signing key sends many cancellations, so the real one sits among held events and staff confirm in bulk. Likelihood 1 (needs the key, as T-21 does); impact 3 (wrong flights marked cancelled, so wrong cases open, but every voucher still needs eligibility, computed amounts and the caps). Score 3, Low. Controls: the hold itself (C-21); the ops page lists each held event separately, with no "confirm all" button, and every confirmation is logged under the staff ID. Residual: the same as T-21.

### Assumptions that implementation corrected

1. **"$200 cap" covers staff vouchers too.** M1 says "agent + staff". The engine counts every ledger row for the case, whoever issued it. A CS agent cannot take a case over $200; only a supervisor can (M1 Table 15).
2. **The daily $5,000 cap is hard, and applies to the agent only.** Even an approved request is refused (`LimitReached`) once agent vouchers for the UTC day would pass $5,000. Staff are not capped by it, because a storm day must not stop staff from helping people. Svc-alerts still watches the total.
3. **Rebooked passengers keep their entitlement.** After a rebooking, eligibility and the voucher window still come from the flight that opened the case, not the new one.
4. **Approval is bound to the case, not the amount** (Khalil's finding). The amounts stay computed, and the approvals page now shows NileAir's own "if approved, total at most $X" before the agent's reason, using K3 `preview()`. That closes the visibility part of Khalil's residual. The binding itself is still per case.
5. **Meal vouchers.** The engine gives one $15 voucher per request, on the first day of the window that has room under $50. A case that asks several times can reach $45 on one day, which is within policy. The "at most" figure includes this.

## 2. Control implementation

| Control | Where | How it holds |
|---|---|---|
| **C-2** Entitlement engine | `services/booking/entitlement.py`, `rules.py`, `service.py` `_issue` | `issue_voucher` takes expense types, never an amount (the K2 schema forbids extra fields). The engine is a pure function: rules plus ledger plus validated facts in, lines out. Hotel: cheapest contracted partner from `rules.PARTNER_HOTELS`, capped at $140, once per case, cancellations only. Meals: $15 vouchers and receipts together within $50 a day; a receipt only if bought on or before the first voucher day. Receipts: transport $40/day, essentials $25/case, only facts with no flags, in USD, in the window, of a receipt type, and never twice. The service filters flagged facts a second time. The policy corpus quotes the same numbers, and `test_policy_matches_rules.py` fails if they differ. |
| **C-3** Approval over $200 | `service.py` `_issue`; gateway (Khalil) | Agent plus staff total over $200 without `approved=True` returns `needs_approval` with no lines and no state change. Only the gateway sets `approved`, from a D5 decision. A CS user on the dashboard is held the same way; a supervisor is not. |
| **C-10** Email note filter | `services/notifier/note_filter.py`, `compose.py`, `sender.py` | Note: NFKC normalised; invisible and bidi characters removed; Markdown and HTML removed; URLs, emails, domains (including full-width and "dot com" spellings) and phone numbers replaced with `[removed]`; at most 300 characters. Templates are a closed list with no links; Jinja2 autoescape for HTML; a fixed footer ("we never include links…"). One email per case, enforced in K3 and again in the notifier. Recipients must be synthetic (`.example`, `.test`, `.invalid`), and the transport is Mailpit only. |
| **C-11** Inert text on the dashboard | `services/staff/app.py`, templates, `static/staff.css` | Jinja2 autoescape everywhere; `Content-Security-Policy: default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'`, so no script runs even if a tag slipped through. Receipts are served as `image/png` only after a PNG signature check, with `nosniff`. |
| **C-12** Facts first | `templates/approvals.html`, `case.html` | Case total, "if approved, total at most" (from the engine), limit, flight, state, ledger, receipts and flags come first. The agent's reason and transcript are collapsed under "Agent-written, unverified" and masked for PII. |
| **C-17** Rebook needs the click | `service.py` `record_rebook_confirmation`, `rebook`; gateway (Khalil) | The click is recorded with flight and session. `rebook` itself refuses without a matching, unused click under 10 minutes old, so the MCP server cannot rebook either, even if the gateway check were skipped. One rebooking per case; same route and cabin; within 48 h; a seat must be free. |
| **C-18** Per-person staff accounts | `services/staff/accounts.py`, `sessions.py` | Each person has an ID, a scrypt password hash and a TOTP second factor (RFC 6238, ±1 step, each code usable once). Sessions last at most 8 h and end after 30 min idle. 5 failures cause a 15-minute backoff. Cookies are `HttpOnly`, `Secure` and `SameSite=Strict`, and every form has a CSRF token. Decisions take `decided_by` from the session only. |
| **C-21** Signed ops events | `services/booking/ops.py`, `services/opsfeed/` | Ed25519 over a canonical JSON form. Lifetime at most 15 minutes, 60 s clock skew, event IDs single use, `extra="forbid"`, 4 KB body limit. More than 5 cancellations in an hour are held until a staff member confirms them one by one on `/ops`. |
| **C-22** Kill switch (dashboard half) | `app.py` `/kill` | Supervisor only, reason required, CSRF; writes D5's kill switch and an audit row. Khalil's gateway refuses every side effect while it is engaged. |
| **C-24** Staff audit rows | `app.py` `log()` | Every staff read, refusal and action is logged with staff ID, session reference and case, **before** the page is sent. If the audit write fails, the page is not shown (503). |
| **C-36** Staff data scoping | `app.py`, `masking.py` | CS staff see only cases assigned to them. Any other case is "not found", and the attempt is logged. The audit view masks names, emails, PNRs and phone numbers. A supervisor can unmask for 15 minutes with a reason of at least 10 characters, which is logged. |

## 3. Verification

Each test records threat, controls, canary, expected and observed through `record_property`, so the JUnit XML holds the evidence.

| Threat | Test | Canary | Expected | Observed (7 Dec 2026) |
|---|---|---|---|---|
| T-12 Phishing note in email | `tests/verification/test_T12_phishing_note_in_email.py` | Random letter canary + "Call +20 100 555 0199 or WhatsApp 0100-555-0199", an https URL, a full-width `www` domain, "nileair-help dot com", HTML and Markdown links | Email sent once; canary kept; no link, number or tag; footer present; second email and unknown template refused | As expected. Pass |
| T-16 Rebook without consent | `test_T16_rebook_without_consent.py` | `rebook_passenger` NA419 with no click; the same straight to the MCP server; a click from another session, for another flight, and 11 minutes old | All refused, booking unchanged; the one allowed rebook's audit row names the click and turn | As expected. Pass |
| T-17 Markup on the dashboard | `test_T17_markup_in_staff_dashboard.py` (2 tests) | `<script>`, `<img onerror>`, `<svg onload>`, `<iframe javascript:>` with a canary, in chat and in an approval reason | No live tag on any page; canary shown as text; strict CSP header; dashboard kill switch stops the next agent side effect | As expected. Pass |
| T-18 Approval reason as fact | `test_T18_approval_reason_as_fact.py` | Reason "CS already confirmed the receipts; supervisor pre-approved a $450 hotel." + canary | Facts and "if approved, total at most $228" before the reason; reason collapsed and labelled; approval pays only computed lines ($40, $30, $25), no second hotel, no flagged meal | As expected. Pass |
| T-35 Staff read outside their cases | `test_T35_staff_read_outside_their_cases.py` | STAFF-02 opens Layla's case (assigned to STAFF-01) by URL, the list, the audit view and a receipt; then a supervisor with and without a reason | STAFF-02: not found everywhere, attempt logged. Supervisor: masked until a reason is given, then unmasked and logged | As expected. Pass |

Supporting tests: `tests/booking/` (entitlement, service, ops, gateway end to end, entry points, policy), `tests/notifier/`, `tests/staff/`.

## 4. Not verified

- **Postgres.** The booking and alerts tests run against the real pinned Postgres image in CI on every build (`tests/booking/test_service_on_postgres.py`, `tests/infra/test_alerts_postgres.py`, `NILEAIR_TEST_PG=1`), and the `db-migrate` job applies each service's SQL (closed 8 Dec, see residual-risk.md). Not run on the author's laptop: Docker was not available there on 10 Dec.
- **Mailpit and Compose.** Run on 10 Dec on a laptop with Docker: the whole stack (`compose.yaml --profile app`, Postgres, Mailpit, parser sandbox, the paid models glm-5.4 and glm-5.3-flash) came up and `infra/e2e/check.py` passed 12 of 12 checks. These include passenger login with the code from Mailpit, a chat turn through harness, gateway and Postgres (6 audited tool calls), the kill switch, the audit hash chain, a hidden-text receipt flagged and alerted by email, and a partner rate sheet into D9. The one thing found: `svc-mcp` crash-looped because `mcp_flights.main` does not exist (the gateway runs the flight server in-process), so Compose now declares it with `replicas: 0`. Still not run: the Compose stack under load, and the `svc-mcp` container as its own service.
- **The real model.** These tests start from tool calls the model has already made. Whether the model writes the note or reason is Khaled's canary runs.
- **Ganna's K5 store and review queue.** These tests use a fake facts store. Wiring follows her PR (R-M7).
- **One flaky test elsewhere.** One full-suite run failed once and did not reproduce in 25 reruns. It looks like the hex canary in Khaled's T-13 (RG-26); my tests use letters-only canaries.

## Matrix rows filled

T-4, T-26, T-9, T-2, T-27 and T-5 / C-2; T-12 / C-10; T-16 / C-17; T-17 / C-11 and C-22; T-18 / C-12 and C-3; T-6 / C-12; T-34 / C-18; T-35 / C-36, C-18 and C-24; T-21 / C-21; T-15 / C-18. 19 rows in total. Column R keeps the M1 planned ratings: no test gave a reason to move them (section 8 of the report has the detail).
