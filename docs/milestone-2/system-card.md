# System card: NileAir Disruption Agent (Milestone 2)

Owner of this card: Mohamed Mansour (Product Owner). Updated 9 Dec 2026 (Omar Khalil) to follow the brief's Appendix B. Status: **course prototype on synthetic data. Not for production use.**

## 1. System overview

A support agent for passengers of NileAir (a fictional airline) whose flight was cancelled or badly delayed. A passenger signs in with a booking reference and an emailed code. The agent explains the disruption and offers rebooking onto a suitable flight, which the passenger confirms with a click. It issues the hotel and meal vouchers the rules allow, and turns validated receipts into travel credit. Anything outside that goes to a human.

The design rule throughout: **the model proposes, deterministic code decides.** The model chooses which tool to call. Code decides whether the call is allowed, who it is for, what it is worth and whether a human must approve it.

Users: passengers of a disrupted NileAir flight, and customer-service staff and supervisors. Deployment: a local Docker Compose stack on course infrastructure, with Mailpit for email and no real airline, booking, person or payment.

## 2. Models and components

| Role | Model | How it is pinned | What it may do |
|---|---|---|---|
| Agent | `glm-5.4` (Z.AI, Anthropic-compatible API) | Provider in `NILEAIR_LLM_PROVIDER` and model ID in `NILEAIR_AGENT_MODEL`; Compose sets both (DD-110) | Call the tools its capability token allows, one call per step, at most 8 per turn. It never sees an amount it could change, and never holds the PNR or the email address |
| Extractor | `glm-5.3-flash` (Z.AI, Anthropic-compatible API) | Model ID in `NILEAIR_EXTRACTOR_MODEL`; Compose sets it (DD-110) | Read a receipt into a fixed JSON schema. No tools. Its output is checked before it becomes a fact (dual-LLM pattern) |
| Embeddings | `BAAI/bge-small-en-v1.5` (local) | Commit `5c38ec7c…` and SHA-256 of every file (AI-BOM) | Rank policy and partner chunks. It changes no state |

Settings are in [model-settings.md](model-settings.md). No temperature is sent (a change since M1, DD-01). Thinking is at its lowest setting, and the client makes no retries, so an outage goes to staff (T-37).

### Components

| Part | What it does | Model? | Owner |
|---|---|---|---|
| Web app and harness (1, 3) | Sign-in, chat, planner–executor loop, conversation memory | Agent model | Mohamed Khaled |
| Receipt intake and retrieval (2) | Receipt upload, parser sandbox, extractor, policy and partner retrieval | Extractor model, embedding model | Ganna |
| Tool gateway and MCP flight server (4.1, 4.2) | Capability tokens, step gate, approvals, kill switch, audit log | No | Omar Khalil |
| Booking, vouchers and entitlement engine (4.3) | Eligibility, case states, rebooking, every amount, $200 and $5,000 caps | No | Mohamed Mansour |
| Notifier (4.4) | One email per case, fixed templates, filtered note, Mailpit only | No | Mohamed Mansour |
| Staff dashboard (5) | Per-person sign-in, cases, approvals, kill switch, audit view, receipt review | No | Mohamed Mansour |
| Platform | Compose, database roles, secrets, CI gates, SBOM and AI-BOM, alerts | No | Rinal |

## 3. Capabilities and authority

| Action | Who decides | Limits |
|---|---|---|
| Explain the disruption and policy | Model, from retrieved policy chunks | Policy text is in `policy/`, versioned and tested against the rules |
| Offer flights | MCP flight server | Same route and cabin, within 48 hours, seats free |
| Rebook | Passenger's click, then code | One rebooking per case. The click must be the same session, same flight and under 10 minutes old |
| Issue vouchers | Entitlement engine | Hotel at contracted rate capped at $140/night, meals $50/day ($15 vouchers), transport $40/day, essentials $25/case. Case total over $200 needs a supervisor. Agent vouchers stop at $5,000 per day across all cases |
| Email the passenger | Notifier | One email per case, fixed template, a note of at most 300 characters without links or numbers |
| Request approval or a human | Model files, staff decide | At most 3 approval items and one handoff per case |
| Anything else | Not possible | The agent has no tool for it |

## 4. Data

- **All data is synthetic:** fictional passengers (for example Layla Haddad, `LAY417`), flights (NA417 Cairo to London), partners and staff. Email addresses are on reserved domains (`.example`, `.test`, `.invalid`). Email goes only to a local Mailpit, and the notifier refuses any other host or domain.
- **Sent to the model provider:** conversation text and tool results after minimisation. No PNR, email address or staff identity (C-15). **Z.AI's data terms are not documented, including how long it keeps this data.** M1 (R7) covers only Anthropic's terms ([model-settings.md](model-settings.md)). Message threads, an API feature we do not use, are not covered by zero data retention. Logs and the audit log are kept for the life of the demo database; nothing is exported outside it.
- **Kept:** bookings, cases, the voucher ledger and the audit log, in Postgres (the Compose build; tests also run on in-memory stores). The audit view masks PII.

## 5. Intended use and out-of-scope use

- **Passengers** of a disrupted NileAir flight, for their own booking.
- **Customer-service staff and supervisors**, through the dashboard, for handoffs, approvals over $200, receipt review and the kill switch.

**Out of scope:** refunds, upgrades, route changes, complaints, legal claims, medical or accessibility needs (all go to staff); passengers without a disruption record; any language other than English in this milestone; any real airline, booking, person or payment.

## 6. Known limitations and failure modes

See [residual-risk.md](residual-risk.md). The main ones:

- A persuasive note or approval reason can still mislead a person, but it can carry no link or number, and it cannot change an amount.
- One supervisor approval lets one later request go over $200, up to what the engine computes (shown to the supervisor as "if approved, total at most").
- Supervisors can read any case if they record a reason.
- Several limits are per process (one worker each) until they all move to Postgres. Sessions, which hold the capability token, stay in the web app's memory by design (C-30).
- TOTP is not phishing resistant.
- A provider outage sends every passenger to staff (accepted).
- Accepted threats: T-7 (prompt and tool schemas can be extracted; they hold no secrets), T-37 (provider outage) and T-38 (no per-source cap inside the gateway; the proxy caps each client).
- Known gaps: the email note filter does not catch numbers or domains spelled out in words (for example "zero one zero ..."); receipt tamper checks (C-34) detect lazy edits only.

### Evaluation

- 1,288 automated tests pass in CI, with 102 skipped because they need a real model, a container or Ollama (run 48557072978 on `d37f26d`, 10 Dec 2026). They include a verification test per mitigated threat, each with a canary input and the expected and observed results recorded.
- End-to-end tests run the real gateway, MCP server and booking service together (Layla's case: rebooked onto NA419; hotel $118 and meal $15 issued; receipts held for approval and then paid as computed).
- Postgres stores, the Compose network and Mailpit are exercised by the CI jobs for them (`tests/infra`, the Postgres job). The real model is run against the injection paths in [real-model-attack-testing.md](real-model-attack-testing.md) and [live-scenario-testing.md](live-scenario-testing.md).
- **Not evaluated:** the real model in a red-team loop at scale; any user study with staff.

## 7. Security controls summary

The full mapping is in the traceability matrix ([NileAir_Traceability_Matrix_M2.xlsx](NileAir_Traceability_Matrix_M2.xlsx)). In short:

- **Least privilege by token:** each passenger session gets a signed token naming its case and mode. The gateway checks every call against it (C-1).
- **No amounts from the model:** `issue_voucher` takes expense types, never an amount. The engine computes every line from rules and validated facts (C-2).
- **Humans at the money and data edges:** supervisors approve over $200 (C-3). Staff confirm mass cancellations (C-21). A kill switch stops all agent side effects (C-22).
- **Untrusted text stays inert:** tool results are reduced to typed fields (C-28). Email notes are filtered (C-10). The dashboard escapes everything under a no-script CSP (C-11) and labels agent text as unverified (C-12).
- **Accountability:** per-person staff accounts with a second factor (C-18). An append-only, hash-chained audit log of every tool call and every staff read and action (C-24, C-33). Staff see only their cases, and PII is masked in the audit view (C-36).
- **Supply chain:** hash-pinned lockfile with a 7-day cooldown, pinned CI actions and images, checksummed model, SBOM and AI-BOM, secret scanning (C-20, C-27, C-38).

## 8. Monitoring and incident response

- **What is logged:** every tool call and its outcome, every staff read and action, each with case, identity, token ID, arguments (cut at 2,000 characters), decision and approver, in an append-only, hash-chained audit log written before the side effect (C-24, C-33; [audit-trail-design.md](audit-trail-design.md)).
- **Who is alerted:** `svc-alerts` checks the log every 30 seconds and alerts supervisors by email (Mailpit) and by a log line. Rules: 21 vouchers in 10 minutes (high); 4 vouchers on one case in an hour (high); 80% and 100% of the $5,000 daily cap (high, critical); 3 hidden-text flags in an hour (high); 11 approvals or 11 handoffs in an hour (high); 5 rejected calls in one session in 10 minutes (high) or 30 in all sessions (critical); a broken audit chain (critical). Alerts hold fixed fields only, never event text.
- **How the agent is stopped:** a supervisor presses the kill switch on the dashboard (reason required, CSRF protected). The gateway then refuses every side effect and revokes tokens (C-22). A handoff stops the agent for that case.
- **Runbook:** [runbook-monitoring-and-incidents.md](runbook-monitoring-and-incidents.md) has one section per alert.

## 9. Reporting issues

Report a vulnerability privately through GitHub's private vulnerability reporting on this repository (Security tab, Report a vulnerability), with benign canary inputs only, the affected component and commit, and the threat ID if known. We aim to acknowledge within 5 working days, confirm, add it to the threat model and matrix, and fix it or document why we accept it. Full text: [SECURITY.md](../../SECURITY.md) and [disclosure-statement.md](disclosure-statement.md).

## 10. Change log

1. No temperature is sent (Khaled, DD-01).
2. C-13 now reads "3 attempts per device, and at most 10 wrong attempts per code in total" (Khaled, DD-47, DD-94).
3. C-17 is enforced in the gateway **and** in K3: single use, same session, same flight, 10 minutes (Khalil, DD-85; Mansour).
4. The MCP server rebooks through the booking service and has no database role (Khalil, F4.9).
5. `jti` is used for revocation and linkage, not as a single-use replay check (Khalil, RQ-25).
6. The booking service reads receipt facts from D2 itself (Mansour, RG-08).
7. Staff vouchers count toward the $200 case cap; the $5,000 daily cap is hard and applies to the agent (Mansour).
8. The approvals page shows what an approval can pay at most (Mansour).
9. New threats T-38 and T-39 (see [residual-risk.md](residual-risk.md)).
10. Every test count, status and name in this card was refreshed on 9 Dec 2026 (Omar Khalil); the earlier version dated 7 Dec said 658 tests and in-memory stores.

Product Owner: Mohamed Mansour. Security questions: see [SECURITY.md](../../SECURITY.md).
