# Audit-trail design (report section 7, Khalil)

Controls: C-24 (audit trail), C-33 (write-ahead audit), C-35 (approval decisions as separate records), C-22 (kill switch), C-36 (PII masking in the audit view). Code: `services/gateway/audit.py`, `services/gateway/d5.py`, `services/gateway/gateway.py`. Contract: K6 (`packages/contracts/audit.py`).

## What is recorded

One audit event (K6 `AuditEvent`) per row: sequence number, audit ID, time, actor, session ID, case ID, tool, arguments, status, a short detail, previous hash and hash. The gateway writes rows for:

| Moment | Row |
|---|---|
| Any call it refuses (bad token, kill switch, handoff, wrong tool, bad arguments, wrong case, wrong step, limit) | One row with status `denied` or `error` and the reason name. |
| Any call it allows | An **attempt** row before the tool runs, and an **outcome** row after. The attempt row's ID is the `audit_id` returned to the harness. |
| A rebooking | An extra row naming the confirmation click it rests on: the flight, the confirmation time, the session and the turn (C-17). |

The token itself is never written. A row carries the token's ID (`jti`) in its detail, which is enough to link every call of one session. Arguments are model-written, so a row keeps them only up to 2,000 characters; longer arguments are replaced by a marker.

Staff actions (approval decisions, kill-switch changes, manual vouchers) are written by the staff dashboard through the same log with actor `staff` or `supervisor` (Mansour). Approval decisions and kill-switch changes live in D5 as their own records (`ApprovalDecision`, `KillSwitch`), carrying the approver's staff ID from the dashboard session and never from agent input.

## Integrity

- **Hash chain.** `hash = sha256(prev_hash + canonical_json(event without hash))`, starting from a zero hash. `AuditLog.verify()` recomputes the chain and fails on any edited, reordered or removed row (tested by `test_audit_is_chained_write_ahead_and_refuses_when_the_write_fails`).
- **Insert-only.** The log has an `append` method and no update or delete. In production, the gateway's database role has `INSERT` and `SELECT` on the audit table only (K8), and the dashboard role has `SELECT` only.
- **Head export.** `AuditLog.head()` returns the newest hash. A scheduled job copies it to a place the gateway cannot write (Rinal). Deleting rows from the end then no longer matches the exported head.
- **Write-ahead (C-33).** The attempt row is written before the tool runs. If the write raises, the gateway returns `error` / `audit unavailable` and runs nothing. A failed outcome row after the side effect is only noted, because the attempt row already records the intent.

## Reading it

- The dashboard shows rows newest first. PII is masked except for supervisors who give a reason, and every read is itself logged (C-36, Mansour).
- Rejected calls are the input to the alert on rejected tool calls, and attempt rows give the voucher and approval rates (C-25, Rinal). Both read the same table.
- To follow one case: filter by case ID. To follow one session: filter by session ID or token ID.

## Decisions

| Decision | Why | Rejected |
|---|---|---|
| Denied calls are audited, not dropped | The harness sends well-formed calls for unallowed tools on purpose (DD-40) so an attack attempt leaves evidence and can alert | Logging only successes |
| Two rows per allowed call | Write-ahead needs the row before the effect; the outcome is only known after | One row written after the effect (an action could happen with no record) |
| Denial reasons are a fixed list | The reason goes back to the model (DD-31); a fixed string cannot carry injected text | Echoing the exception or argument text |
| Cap of 200 calls per token | A token lives 30 minutes; without a cap, one session could fill the table | No cap |

## Residual risk

- **A compromised gateway can write false rows.** M1 puts the gateway inside the trusted base. The exported head and the insert-only role limit rewriting of old history, not what a compromised gateway writes from now on.
- **Calls with no valid token are not capped per source.** The gateway never sees the address, so the cap belongs at the reverse proxy (Rinal, RQ-24).
- **Outcome rows can be lost** if the store fails right after a side effect. The attempt row is still there.
- **In-memory only today.** The Postgres sink and its insert-only role are not built yet; the tests run on the in-memory log, which has the same methods.
