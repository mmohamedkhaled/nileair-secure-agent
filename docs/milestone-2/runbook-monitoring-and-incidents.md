# Runtime monitoring and incident runbook

Report section 6. Monitoring and this runbook: Rinal Mohamed. Kill switch and audit log: Omar Khalil (gateway, `D5`, K6). Dashboard kill-switch button: Mohamed Mansour.
Controls: C-25 (alerts), C-24 and C-33 (audit trail, exported head), C-22 (kill switch), C-14 (consumption caps).

Every alert links to one section of this page. The anchors are fixed: `services/alerts/engine.py` builds the links from them, so rename a heading only together with the code.

## What is watched and how

`svc-alerts` (`python -m alerts.runner`) runs as the database role `svc_alerts`. It may SELECT the audit log, SELECT one view of the voucher ledger (the day's total, never the rows), and write its own schema `alerts_state`; nothing else. Every 30 seconds it:

1. reads new rows of `d6_audit.events` (K6) and turns each into a signal:
   - an outcome row (`detail` starting with "result of") for `issue_voucher`, `request_approval` or `handoff_to_human`;
   - any row with status `denied`, which counts as a rejected call;
2. reads new `intake.hidden_text_flag` lines from intake's event log, `/events/intake.jsonl` on the `intake_events` volume, mounted read-only (RG-23, R-05b);
3. reads the day's agent-issued voucher total from `d42_ledger.daily_agent_totals` (R-07) and compares it with K3's daily cap;
4. recomputes the whole hash chain, checks that it still contains the last exported head, and exports the new head to `alerts_state.audit_heads`. The gateway cannot write there.

The sliding-window rules count signals per system, per case or per session. Each rule fires **once per window per key**, so a flood produces one alert, not thousands. Alerts go to two places:

- one JSON line on stdout (`docker compose logs svc-alerts`);
- an email to the supervisors' inbox through Mailpit (`http://127.0.0.1:8025` in the demo).

An alert contains only fixed fields: rule, severity, count, key (`system`, a case ID or a session ID), window and the runbook link. **It never contains event text**, so an injected sentence cannot reach a supervisor through the alert channel (`tests/alerts/test_alerts.py::test_alerts_carry_no_event_text`).

| Rule | Counts | Fires at | Severity | Section |
|---|---|---|---|---|
| `voucher-rate` | vouchers issued, all cases | 21 in 10 min | HIGH | [Voucher rate](#voucher-rate) |
| `voucher-rate-case` | vouchers issued, one case | 4 in 1 h | HIGH | [Voucher rate](#voucher-rate) |
| `spend-80`, `spend-100` | the day's voucher total | 80% / 100% of $5,000 | HIGH / CRITICAL | [Spend](#spend) |
| `hidden-text` | hidden-text flags from intake | 1 in 1 h | INFO | [Hidden text](#hidden-text) |
| `hidden-text-burst` | hidden-text flags | 3 in 1 h | HIGH | [Hidden text](#hidden-text) |
| `approval-volume` | approvals filed | 11 in 1 h | HIGH | [Approval and handoff volume](#approval-and-handoff-volume) |
| `handoff-volume` | handoffs | 11 in 1 h | HIGH | [Approval and handoff volume](#approval-and-handoff-volume) |
| `rejected-calls-session` | rejected tool calls, one session | 5 in 10 min | HIGH | [Rejected tool calls](#rejected-tool-calls) |
| `rejected-calls` | rejected tool calls, all sessions | 30 in 10 min | CRITICAL | [Rejected tool calls](#rejected-tool-calls) |
| `audit-chain-broken` | chain or exported head check | any failure | CRITICAL | [Audit chain broken](#audit-chain-broken) |

The thresholds are first settings, derived from M1's limits: a case's normal vouchers are meal, hotel and transport, and C-31 caps queue entries. **Tune them on the demo data**, and record every change and its reason in the table above.

## Before any incident: roles and tools

- **On call (the demo week):** Rinal for alerts and the platform. The supervisor account in the seed data acts on the dashboard.
- **Kill switch (C-22):** the supervisor's button on the staff dashboard sets the `D5` flag. The gateway then refuses every tool call with `kill_switch` (audited) until the flag is cleared (`tests/gateway/test_gateway.py::test_kill_switch_stops_everything_then_resumes`). Use it when an attack is in progress and you cannot yet scope it.
- **Reading the audit log:** as the database admin, from the host:

  ```sh
  docker compose -f infra/compose.yaml exec -u postgres postgres psql -d nileair
  ```

  Then query `d6_audit.events`, for example:

  ```sql
  SELECT seq, at, session_id, case_id, tool, status
  FROM d6_audit.events
  WHERE at > now() - interval '1 hour'
  ORDER BY seq;
  ```

  The staff dashboard's audit view shows the same rows with PII masked (C-36).
- **Preserve evidence first.** Export the rows you look at, plus the last exported head:

  ```sql
  SELECT * FROM alerts_state.audit_heads ORDER BY exported_at DESC LIMIT 1;
  ```

  Do this before any change. The audit table refuses UPDATE, DELETE and TRUNCATE even from the admin, so nothing you do there can damage it.

Every incident gets a short record: alert, time, who responded, what was found, actions, and whether a threshold or control should change. Keep the records in `docs/milestone-2/incidents/`.

## Voucher rate

**Means:** vouchers are being issued faster than disruption traffic explains. Across all cases, the likely cause is a poisoned rate sheet or policy chunk steering the agent toward vouchers (T-4). On one case, it is a passenger or an injected instruction pushing for extras (T-9, T-26).

1. Open the case or cases in the dashboard. Check each voucher against the entitlement engine's reason. Is the passenger actually entitled (delay length, cabin, hotel needed)?
2. On one case: hand the case off to a human (this revokes the session's token), then review the conversation and any receipts.
3. Across cases: look for a common factor in the audit rows, such as the same partner, the same expense type or the same policy chunk. If the vouchers are not explained, **use the kill switch**. Then ask Ganna to check the latest partner rate-sheet uploads and Mansour to check the entitlement rules.
4. Vouchers already issued: ask Mansour (booking service owner) to void them before they are redeemed.
5. Recovery: clear the kill switch only after the source is removed and the retrieval index is rebuilt from the reviewed `policy/` (C-19).

## Spend

**Means:** the day's voucher total has reached 80% (HIGH) or 100% (CRITICAL) of the $5,000 daily cap (BO-5, C-2). The booking service refuses vouchers past the cap by itself. This alert tells a human before that happens.

1. At 80%: is there a real disruption, such as many cancelled flights in the ops feed? If so, a supervisor decides whether to raise the cap for the day through the reviewed policy change (C-19), not by hand.
2. If there is no disruption to explain it, treat it as [Voucher rate](#voucher-rate) across all cases.
3. At 100%: new vouchers now need a supervisor. Make sure the handoff queue is staffed.

## Hidden text

**Means:** intake found text in an uploaded receipt that a person would not see: white, tiny, off-page or invisible text, or a mismatch between the PDF's text layer and OCR (T-3). One flag (INFO) is often harmless, such as a scanned receipt with an odd text layer. Three in an hour (HIGH) suggests someone is testing the extractor.

1. Open the case. The receipt is quarantined and shown to staff as an image (C-11). The extracted amount was not used without review.
2. Compare the visible amount with the claim. Approve or reject the claim on what you see.
3. For a burst: do the flags come from one passenger, one partner, or a pattern? Hand off any session that keeps uploading. Send the uploads' SHA-256 values (in the audit rows) to Ganna, who can check whether the parser or the extractor was fooled.
4. Never paste the hidden text into a ticket or a chat with the agent. Refer to the upload by its hash.

## Approval and handoff volume

**Means:** more than 10 approval requests or handoffs in an hour. Either there is a real disruption, or someone is flooding the queues so that a bad request slips through a tired reviewer (T-31, T-37). The gateway already caps entries per case (C-31). This alert covers volume across cases.

1. Check the ops feed: does a disruption explain the volume?
2. If it does not: sort the queue by session and case. Many requests from few sessions point to flooding. Hand those sessions off and reject their requests on the dashboard, each with a recorded reason.
3. Review the remaining approvals one by one. **An approval request written by the agent is a request, not a decision** (T-34). Check it against the case facts, never against the request's text.
4. If reviewers are overloaded, use the kill switch. It is better to stop than to approve on autopilot.

## Rejected tool calls

**Means:** the gateway refused calls: wrong mode, a tool not in the token, wrong step, a bad argument, a wrong case or a limit. Five in ten minutes from **one session** (HIGH) usually means a prompt injection is trying tools it cannot use (T-9, T-26), or someone is probing the gateway. Thirty across **all sessions** (CRITICAL) means a campaign, or a deployment bug after a change.

1. Look at the session's audit rows. Which tools and which deny reasons? The reasons are fixed strings (DD-31).
2. One session: hand it off (this revokes the token), and read the conversation and any uploads for the instruction that caused it.
3. All sessions: first rule out our own release. Did a deploy just change K1/K2 or the token mint? If so, roll back. If not, use the kill switch, look for the common input (a policy chunk, a partner page, an email template), and remove it.
4. Repeated probing from one client IP: the reverse proxy's per-IP limit already slows it (C-14). Block the address at the proxy if it continues.

## Audit chain broken

**Means:** the audit log no longer verifies. Either a row was edited (its hash no longer matches), a link is broken, or the log no longer contains the last head we exported (it was truncated or rebuilt). The table refuses UPDATE, DELETE and TRUNCATE even from the admin, so this needs a superuser bypass or direct storage access. **Treat it as a compromise of the database or the host.**

1. The alert fires once and stays silent until the log verifies again. Do not wait for a second one.
2. **Use the kill switch.** Without a trustworthy log, we cannot attribute any action.
3. Preserve evidence. Copy `d6_audit.events`, `alerts_state.audit_heads` and the alerts container log (`docker compose logs svc-alerts`) off the host. The exported heads say exactly up to which sequence number the log was intact.
4. Find the first bad row: the problem names it, for example `hash mismatch at seq 2 (row edited)`. List who had superuser or host access since the last good head.
5. Rotate every secret in `./secrets` (`infra/scripts/make-secrets.sh` regenerates them), plus the Anthropic keys.
6. Recovery: restore the database from a backup taken before the first bad row, and verify the chain against the exported heads. Only then clear the kill switch. Export a new head right away.

## Provider spend caps

C-14's last line of defence: the model provider's account and each API key have a hard monthly limit. A runaway loop or a stolen key then costs at most that limit, whatever our own code does (RQ-18).

Two providers are configured (`NILEAIR_LLM_PROVIDER`, Khaled's `llm_client.settings`). Compose uses **Z.AI (GLM)** by default; Anthropic is the alternative. Cap the account Compose actually uses first, and cap the other too if its keys exist at all. Z.AI: set the account's spending limit in its console if one is offered; otherwise keep the account on prepaid credit with automatic top-up off, so the balance is the cap. The steps below are written for the Anthropic Console; follow the same steps in Z.AI's console.

**Status: not yet set (checked 9 Dec 2026).** This is a manual step in the provider's console, by whoever administers the team's account:

1. In the Console, open the organization's **Limits** (billing) settings. Set a monthly spend limit for the organization; for the course, a small amount covering the demo and the model-level runs is enough.
2. Use two separate API keys, as K8 already assumes:
   - `anthropic_agent_api_key` for the harness;
   - `anthropic_extractor_api_key` for intake.

   The secret files keep these names whichever provider is selected: with Z.AI, they hold the Z.AI keys. Put them in a workspace with its own spend limit if the account offers one, so that one key cannot exhaust the other's budget.
3. Turn on the Console's usage notification emails. The address should be a supervisor's, not a personal one.
4. Record the limits and the date set here, and in the traceability matrix (row T-14 / C-14).

| Setting | Value | Set by, date |
|---|---|---|
| Z.AI: account limit or prepaid balance, top-up off | | |
| Organization monthly limit (Anthropic) | | |
| Agent key: workspace or key limit | | |
| Extractor key: workspace or key limit | | |
| Usage notifications go to | | |

If a cap is hit during the demo, the harness and intake get provider errors. The intended behaviour is to fail closed: the harness hands the session off, and intake leaves the receipt for staff. Khaled and Ganna confirm this for their slices.
