# Requests for other owners: Khaled's slice

Owner: Mohamed Khaled (Agent & LLM). Covers the shared LLM client, the harness and the passenger web app.

These are the things Khaled's slice needs from other team members: a change in their code, a confirmation of an assumption, or a decision the team must agree. Khaled's code works against fakes and local adapters until each one is resolved. Each entry links to the design decision (DD-nn) in [design-decisions.md](design-decisions.md) that explains it.

**Status:** *Open* means not yet answered; *Done* means resolved, with the date and outcome.

## Omar Khalil: gateway (K2), audit (K6), Security Architect

| ID | Request | Why | Decision | Status |
|---|---|---|---|---|
| RQ-01 | Tell Khaled when K2 (`tool_calls.py`) is frozen, and before any later change. | The model's tool schemas are generated from K2 automatically, so every K2 change reaches the model at once. | DD-23 | Open |
| RQ-02 | Confirm the gateway result shapes the harness assumes: `search_policy` → `{"chunks": [...]}` with K4 `Chunk` fields; `get_booking` → `{"segments": [...]}`; `search_flights` → `{"flights": [...]}`, each with `flight_id`, `flight_number`, `origin`, `destination`, `departs_at` (ISO time), `cabin`; `get_case_facts` → `{"facts": [...]}` with K5 `CaseFact` fields; `issue_voucher` → K3 `IssueResult`; `rebook_passenger` → K3 `RebookResult`. | The harness now keeps only allow-listed fields of every result (DD-98) and drops everything else, including free-text remarks. A different shape means the model gets an empty result, no chunks, or no Confirm buttons: never extra data. | DD-31, DD-15, DD-83, DD-87, DD-98 | Open |
| RQ-03 | Make the gateway refuse `rebook_passenger` unless K3 has a recorded confirmation for that case and flight. | The passenger's click only records the confirmation; the gateway enforces it. Without this check, C-17 depends on the model. | DD-85 | Open |
| RQ-04 | Confirm how `handoff_to_human` is allowed. M1 says "always allowed", but the fake gateway allows only tools listed in the token. | The harness hands off with the session's own token. Action tokens now list `handoff_to_human` explicitly; Q&A tokens can't (K1), so guest sessions stop without a handoff. | DD-39, DD-66 | Open |
| RQ-05 | Agree DD-47 and DD-94 together: "3 attempts per code" (C-13) is counted per device, and each code also dies after 10 wrong attempts in total. | Read literally, C-13 lets an attacker lock a passenger out (T-36). Per-device counting alone left guessing unbounded for an attacker with many addresses (found in the security review); the 10-in-total cap bounds it. Together they change the wording of an M1 control, so Khalil, as Security Architect, should agree. | DD-47, DD-94 | Open |
| RQ-06 | Make sure denied tool calls are audited and feed the rejected-call alert. | The harness deliberately sends a valid call for an unallowed tool to the gateway, so the attempt is recorded (C-24) and can alert (C-25), rather than hiding it. | DD-40 | Open |
| RQ-25 | Key the gateway's token replay check on the token's `jti`, never on the token string. | K1 now rejects non-canonical encodings (DD-105), so one token has one string form, but the claim `jti` is what the design names as the replay key. | DD-105 | Open (new, Task 11) |
| RQ-30 | When `rebook_passenger` names a flight other than the one the passenger clicked, refuse with a reason of its own (for example "not the confirmed flight") instead of "passenger confirmation needed". | In the live runs the model sent `NA-419` (the flight number) after a valid click on `NA419-20261107`. The refusal said confirmation was needed, so the model asked the passenger to click again; the click was fine, the ID was wrong. A distinct reason would let it correct the ID itself. C-17 is unchanged: the call is still refused. | DD-115 | Open (new, live scenarios) |

## Mohamed Mansour: booking and vouchers (K3), notifier, Product Owner

| ID | Request | Why | Decision | Status |
|---|---|---|---|---|
| RQ-07 | Add a K3 method that lists a case's issued vouchers (for example `list_vouchers(case_id) -> list[VoucherLine]`). | The entitlement panel must read amounts from the ledger, never from agent text (C-2). It uses a fake until this exists. | DD-84, DD-90 | Open |
| RQ-08 | Confirm what `record_rebook_confirmation(case_id, flight_id)` does, and that the gateway can read it when checking `rebook_passenger` (with RQ-03). | The click records only; the rebooking happens through the gateway. | DD-85 | Open |
| RQ-09 | Decide who sends login-code emails. K3's `send_email` is case-scoped, and a passenger logging in has no case yet. | The web app uses its own `CodeSender` (SMTP to Mailpit) for now. | DD-53 | Open |
| RQ-10 | Confirm that `get_booking(pnr)` raises `LookupError` for an unknown PNR. | The login adapter treats `LookupError` as "no such booking". Any other error would break the login page instead. | DD-51 | Open |
| RQ-11 | Confirm that `check_eligibility` always returns a `case_id` when `eligible` is true. | The web app fails closed: "eligible" without a case ID gives Q&A mode, never action mode. | DD-65 | Open |
| RQ-12 | For the final report (Mansour assembles it): include the changes from Milestone 1 in Khaled's sections. These are temperature removed (DD-01) and the changed C-13 wording (DD-47, DD-94). | They change the M1 design and must be reported. | DD-01, DD-47, DD-94 | Open |
| RQ-26 | Let the click record say which session and turn it came from: for example `record_rebook_confirmation(case_id, flight_id, session_id)`, with the gateway linking it to the `turn_id` of the following `rebook_passenger` call. | M1's C-17 says the "audit record links the call to that click and turn". Today the web app can pass only the case and flight, so nothing identifies the click. (With RQ-03 and RQ-08; Khalil for the gateway side.) | DD-85 | Open (new, Task 11) |
| RQ-27 | Add a way for customer-service staff to send a login code from the dashboard. | The last T-36 residual: an attacker who uses up a PNR's code emails and kills the latest code can still make one passenger wait for the hour to roll over (DD-96). Staff sending a code is the real fallback. | DD-96 | Open (new, Task 11) |

## Omar Ganna: intake, extractor and retrieval (K4, K5, K7)

| ID | Request | Why | Decision | Status |
|---|---|---|---|---|
| RQ-13 | Agree the `extract_json(system, messages, schema)` interface for the extractor. | It is the shared LLM client's tool-less, single-schema mode (C-4). | DD-09 | Open |
| RQ-14 | Review the draft receipt schema (`llm_client/receipt_schema.py`): the currencies (EGP, USD, EUR), the `confidence` field, and line items. Then move the final version into intake. | It keeps C-28 (no free-text field) and maps onto K5 `CaseFact`. Range checks belong in the validator (C-5). | DD-10 | Open |
| RQ-15 | Optional: reuse `llm_client.redaction` before extractor calls. | C-15 asks for PII redaction from documents too, before every provider call. | DD-22 | Open |
| RQ-16 | Publish the K7 seed fixtures for Layla's NA-417 case (with NA-419 as the alternative). | The web app and harness use their own synthetic test data until then; the demo needs the shared fixtures. | — | Open |
| RQ-29 | Review and approve the extractor change in `services/intake/extractor.py` (joins "EGP 1 700.00" into "EGP 1700.00" before the reader sees it, plus one prompt line). Then run R0–R4 again on glm-5.3-flash to confirm the misreads are gone. Optionally, add your other fix: flag a fact whose amount is not printed in the text layer. | The 8 Dec runs read "EGP 1 700.00" as 700.00 (14 USD paid instead of 34 USD). Segment 4 of the demo shows that amount. The file is in your slice, so the PR needs your approval. | DD-114 | Open (new, demo fixes) |

## Rinal Mohamed: platform, CI and supply chain (K8)

| ID | Request | Why | Decision | Status |
|---|---|---|---|---|
| RQ-17 | Add the new dependencies to the hash-pinned lock file and the SBOM: `anthropic` 2.x (Apache-2.0, a licence change from 1.x) with `httpx2` (BSD-3-Clause); `fastapi`, `jinja2`, `uvicorn`, `python-multipart`; and `httpx` (tests only). `anthropic` 2.12.0 was one day old when admitted; if the team uses a waiting period for new releases, the range allows locking an older 2.x. | C-20, C-27. Rinal owns the lock file. | DD-11, DD-57 | Open |
| RQ-18 | Set a monthly spending cap on the Anthropic account and on the harness's API key. | M1 lists "provider spend caps" under C-14. It is the last line behind every other limit. | DD-70 | Open |
| RQ-19 | Add `llm_client`, `harness` and `webapp` to ruff's `known-first-party` in `pyproject.toml` (or set `src = ["packages", "services"]`). | Ruff treats them as third-party now; a stale local cache once made CI fail on import order. | — | Open |
| RQ-20 | Add `ruff format --check .` to CI. | The quality gate in Khaled's brief includes it; CI runs only `ruff check` and `pytest`. | — | Open |
| RQ-21 | Run CI tests with `pytest --junitxml=…` and upload the report as an artifact. | The verification tests record threat, canary, controls, expected and observed with `record_property`; the brief wants those values visible in CI. | — | Open |
| RQ-22 | Give `svc-harness` its database role (K8) for conversation memory (D3). | Memory is held in process for now; the database version keeps the same methods. | DD-34 | Open |
| RQ-23 | Mount the token signing key (`NILEAIR_TOKEN_PRIVATE_KEY_FILE`) into `svc-webapp` only, and the public key into `svc-gateway` only. | The web app refuses to start without the private key; only it may sign tokens (K1, C-30, C-38). | DD-66 | Open |
| RQ-24 | Make the reverse proxy in front of `svc-webapp` pass the real client IP address, and configure the web app to trust only that proxy (never `X-Forwarded-For` from anyone else). | Per-IP limits (code requests, guest sessions, the backoff key) read the client IP. Behind a proxy, every passenger would otherwise share one address. Since DD-95 a shared address no longer blocks logins, but the per-IP request and guest-session limits would still apply to everyone at once. | DD-50, DD-60, DD-95, DD-97 | Open (new, Task 10; updated Task 11) |
| RQ-28 | Run `svc-webapp` (with the in-process harness) as **one** uvicorn worker until the limit stores move to Postgres, and set a 16 KB request-body limit on the reverse proxy. | Rate limits, login codes, sessions, budgets and the anti-forgery and challenge keys live in process memory (DD-34, DD-102). With several workers every limit is multiplied and forms fail across workers. The app refuses bodies over 16 KB itself (DD-99); the proxy limit stops them before they reach Python at all. | DD-99, DD-102 | Open (new, Task 11) |
