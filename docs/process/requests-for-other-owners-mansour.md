# Requests for other owners: Mansour's slice

Owner: Mohamed Mansour (Product Owner). Covers the booking and voucher service with the entitlement engine (4.3, K3), the notifier (4.4), the staff dashboard (5), the flight-ops simulator and the policy corpus.

This page has two parts:

- **Answers:** replies to what Khaled (RQ-nn), Rinal (R-nn) and Ganna (RG-nn) asked of this slice. Owners update the status column in their own files after checking each answer.
- **Requests:** what this slice now needs from others (R-M1 to R-M7).

Everything referenced is on the branch `mansour/core-dashboard-notifier`.

## Answers to Mohamed Khaled

| ID | Request (short) | Answer | Status |
|---|---|---|---|
| RQ-07 | A K3 method listing a case's vouchers | Done: `list_vouchers(case_id) -> list[VoucherLine]`, oldest first, straight from the ledger. `VoucherLine` also gained `issued_at` and `issued_by` (`"agent"` or a staff ID), both with defaults. Your `FakeLedger` can be replaced by a one-line adapter (R-M6). | Done, 7 Dec |
| RQ-08 | What `record_rebook_confirmation` does | It records the click only, and the gateway reads it back with `get_rebook_confirmation`. It now takes `session_id` (RQ-26). It moves the case to `rebook_pending_confirmation`, and back to its previous state if the click is not used within 10 minutes. It raises `ValueError` for a flight the case could not be rebooked onto, or for a case that has already been rebooked. `rebook()` refuses without a matching, unused, fresh click too, so C-17 does not depend on the gateway alone. | Done, 7 Dec |
| RQ-09 | Who sends login-code emails | The web app keeps its own `CodeSender`. K3's `send_email` stays case-scoped on purpose: a login has no case, and a notifier that could mail any booking address would be a wider tool than C-10 needs. Suggestion: call `notifier.sender.check_recipient(email)` in `SmtpCodeSender` so login codes also go only to synthetic addresses. | Decided, 7 Dec |
| RQ-10 | `get_booking` raises `LookupError` for an unknown PNR | Confirmed and tested (`tests/booking/test_service.py`). `get_case` does the same for an unknown case. | Done, 7 Dec |
| RQ-11 | `check_eligibility` always gives a `case_id` when eligible | Confirmed and tested. It opens the booking's one case if needed (RG-10). Reasons are fixed strings, never built from input. | Done, 7 Dec |
| RQ-12 | Report: carry Khaled's M1 changes (temperature removed, C-13 wording) | Accepted. Both are listed under "Changes from Milestone 1" in [system-card.md](../milestone-2/system-card.md) and in [residual-risk.md](../milestone-2/residual-risk.md). | Done, 7 Dec |
| RQ-26 | The click records its session | Done: `record_rebook_confirmation(case_id, flight_id, session_id)`. Khalil's gateway already checks `conf.session_id == claims.sid` and writes the click and turn into the audit row (T-16 test). | Done, 7 Dec |
| RQ-27 | Staff can send a login code | Dashboard side done: on a case they may open, staff get a "Send the passenger a login code" button, logged under their ID. It calls a one-method Protocol, `send_code_for(pnr)`. The web app needs to provide it (R-M6). | Waiting on R-M6 |

## Answers to Rinal

| ID | Request (short) | Answer | Status |
|---|---|---|---|
| R-01 | `main.py` for each service | Done: `booking.main:app` (`/healthz` and signed ops events only; K3 is in process, see R-M4), `notifier.main:app` (`/v1/send` with a caller key), `staff.main:app` and `python -m opsfeed.main`. They read only K8 (`read_secret`, env names). They need the secrets in R-M1 to R-M3 before they start in Compose. | Done, 7 Dec (needs R-M1–R-M3) |
| R-03 | REVOKE decision writes from `svc_gateway` | Done in [`services/staff/sql/001_d5_dashboard.sql`](../../services/staff/sql/001_d5_dashboard.sql): decisions and the kill switch are read-only for `svc_gateway`, assignments are invisible to it, and nobody may update or delete decisions or kill-switch history. Not yet run against Postgres. | Done, 7 Dec (to run, R-M4) |
| R-07 | The day's voucher total for spend alerts | Done twice: K3 `daily_issued_cents(day)` (agent-issued vouchers, UTC day, all cases), and the view `d42_ledger.daily_agent_totals(day, cents)`, with SELECT for `svc_alerts` on the view only ([`services/booking/sql/001_d41_d42.sql`](../../services/booking/sql/001_d41_d42.sql)). The engine also enforces the $5,000 cap itself (`LimitReached`), so the alert is detection on top of prevention. | Done, 7 Dec |
| R-08 | GitHub username | Confirmed: `Hamdy1337`. | Done, 7 Dec |
| R-11 | Advisory drill answer for this slice | This slice adds **no** new dependency: TOTP and password hashing use the standard library (`hmac`, `hashlib.scrypt`), and everything else (FastAPI, Jinja2, Pydantic, cryptography) was already locked. A Jinja2 or FastAPI advisory would affect the notifier and the dashboard. | Ready |

## Answers to Ganna

| ID | Request (short) | Answer | Status |
|---|---|---|---|
| RG-04 | A flagged fact is never paid; payment reads `payable_facts` only | Confirmed, and enforced twice: the booking service reads `payable_facts` only, and the engine also skips any fact that has a flag, in case a store forgets (test `test_flagged_fact_not_paid_even_if_the_store_returns_it`, and every flag in `test_a_flagged_fact_is_never_paid`). | Done, 7 Dec |
| RG-05 | Every amount is USD cents; placeholder rates | Confirmed. The engine refuses any fact whose currency is not `USD`. Rates 1 USD = 50.00 EGP and 1 EUR = 1.10 USD accepted as synthetic placeholders. | Done, 7 Dec |
| RG-06 | Receipt policy numbers | Accepted as proposed: hotel receipts never paid (`not_covered`); meals $50/day; transport $40/day; essentials $25/case. They are in `booking/rules.py` and in `policy/compensation.md` and `policy/receipts.md`; `tests/booking/test_policy_matches_rules.py` fails if text and rules disagree. The meal voucher value is $15. | Done, 7 Dec |
| RG-07 | "Meal bought before a meal voucher" | Done: a meal receipt is repaid only if dated on or before the day of the case's first meal voucher, and always within the $50 day. | Done, 7 Dec |
| RG-08 | How the engine receives receipt facts | Decision: the booking service reads `payable_facts(case_id)` itself, through the K5 `CaseFactsStore` Protocol. K3 stays as it is, and the payment path lives in one service. This adds one flow (D2 → 4.3, read only) to the Level 2 diagram and needs `SELECT` on `d2_facts` for `svc_booking` (R-M4). Rejected alternative: the gateway passes facts into `issue_vouchers`, which would make the gateway part of the money path's input. | Decided, 7 Dec (R-M4) |
| RG-09 | K7 additions cover eligibility | Yes. `BookingService.from_fixtures` reads `disruptions`, `check_ins` and `cases` when present, and the eligibility rules use them (ticketed before the announcement, checked in, not refunded). `booking.testing` mirrors your v0 fixtures until your PR merges. | Done, 7 Dec |
| RG-10 | One case per booking | Agreed, including your window rule (the disruption day and 2 days after) and "a disruption after a rebooking goes to staff" (one rebooking per case). | Done, 7 Dec |
| RG-11 | Front matter in `policy/` | Done: every file starts with `doc_id` and `version`, tested. | Done, 7 Dec |
| RG-12 | Flagged receipts on the dashboard | Done on the dashboard side: the case page lists `review_queue()` items for that case, shows `preview(upload_id)` as an image only after checking the PNG signature, and offers approve and decline (fixed reason codes) with the staff ID from the session. Approve takes an optional lower amount in dollars, so an over-limit receipt can be paid up to the day's cap instead of only declined; your desk still enforces "keep or lower" and the cap, and a refusal is shown to staff and logged (24c252c). It plugs in through a Protocol in `staff/app.py` (R-M7). | Done, 7 Dec; lower amount 8 Dec |

## Requests from this slice

| ID | To | Request | Why | Status |
|---|---|---|---|---|
| R-M1 | Rinal | Add two K8 secrets: `opsfeed_signing.key` (svc-opsfeed only) and `opsfeed_signing.pub` (svc-booking only). `python -m opsfeed.main keygen` creates them. | C-21: the booking service applies only events signed by the ops feed. | Open |
| R-M2 | Rinal | Add the K8 secret `notify_caller_key` (svc-booking and svc-notify), and the env names `NILEAIR_NOTIFY_URL` and `NILEAIR_SEED_FILE`. | Only svc-notify is on the `mail` network, so the booking service calls it over HTTP. The key stops any other container on the backend network from sending email. | Open |
| R-M3 | Rinal | Add the K8 secret `staff_accounts.json` (svc-staff only). | It holds the staff password hashes and TOTP secrets (C-18). | Open |
| R-M4 | Rinal (with Khalil) | Database: (a) run `services/booking/sql/001_d41_d42.sql` and `services/staff/sql/001_d5_dashboard.sql` after the init script; (b) give `svc_booking` SELECT on `d2_facts` (RG-08); (c) revoke `svc_mcp`'s write access to `d41_bookings`, because the MCP server now rebooks through 4.3 (Khalil's F4.9 change); (d) give `svc_staff` INSERT on `d6_audit.events`, or route staff audit rows through the gateway. The audit-trail design says the dashboard writes staff actions to the same log, but today `svc_staff` may only read it. | Table 13 and the revised diagram must match the grants. | Open |
| R-M5 | Khalil | Gateway, all small: (a) allow `rebook_passenger` in `compensated`: today a passenger who gets vouchers before choosing a flight can no longer be rebooked (the one-rebooking limit still applies); (b) map K3 `LimitReached` (daily cap) to `DenyReason.LIMIT_REACHED` instead of `INTERNAL_ERROR`; (c) on `handoff_to_human`, also call K3's `hand_off(case_id)`, which closes your "two sources for handed off" residual; (d) give D5 a `handoff_cases()` list, so the dashboard need not ask case by case; (e) approve the K3 additions as a consumer (all additive). | Your threat-model revision asked for the K3 state machine; it is now in the K3 docstring. | Open |
| R-M6 | Khaled | Web app: (a) `CoreServicesConfirmations.record` must pass `session_id`, and treat `ValueError` as "couldn't confirm"; (b) replace `FakeLedger` with `core.list_vouchers`; (c) provide `send_code_for(pnr)` for the dashboard (RQ-27); (d) RG-26 (T-13's hex canary) also failed once in my runs; my tests use letters-only canaries (`core_lab.letter_canary`). | (a) the real K3 needs the session, or every confirmation fails with a TypeError. | Open |
| R-M7 | Ganna | Confirm that `ReceiptReview.preview(upload_id)` returns PNG bytes and that `review_queue()` items have `upload_id`, `case_id`, `fact_id`, `flags` and `reason`, as the dashboard Protocol assumes. | RG-12 wiring. | Open |
