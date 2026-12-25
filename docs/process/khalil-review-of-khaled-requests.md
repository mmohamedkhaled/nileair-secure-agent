# Security Architect review: Khaled's requests to Khalil

Reviewer: Omar Khalil (Security Architect). Source: `requests-for-other-owners.md`, RQ-01 to RQ-06 and RQ-25, read against the M1 control catalog (Table 14, Table 20) and the K1/K2/K3/K6 contracts on `main` (def93bc).

Verdicts: **Accept** = agreed as written. **Accept with change** = agreed, and the change below goes into the contract or the gateway. Nothing here is implemented yet: `services/gateway/` and `services/mcp_flights/` hold only a README.

| ID | Verdict | Summary |
|---|---|---|
| RQ-01 | Accept with change | Freeze K2 after the three fixes below, then notify Khaled. |
| RQ-02 | Accept with change | Shapes agreed; I will add result models to K2 so both sides share them. |
| RQ-03 | Accept | Gateway refuses `rebook_passenger` without a matching confirmation. Needs a K3 read method. |
| RQ-04 | Accept | "Always allowed" in M1 means at every step of action mode, not in Q&A. |
| RQ-05 | Accept with change | DD-47 + DD-94 approved. Record as a change to C-13. |
| RQ-06 | Accept with change | Denied calls are audited, including bad tokens; add a flood cap. |
| RQ-25 | Accept with change | Key on `jti`, but not as single-use: one token serves a whole session. |

## RQ-01: K2 freeze

K2 is still marked DRAFT and its freeze date (20 Nov) has passed. I will freeze it after these changes, because every K2 edit reaches the model (DD-23):

1. `ToolCallResponse.reason` becomes a closed enum of fixed strings (for example `tool_not_allowed`, `wrong_step`, `needs_confirmation`, `kill_switch`, `limit_reached`). DD-31 puts the reason in front of the model, so the gateway must never build it from input, args or exception text. The fake gateway currently returns `str(exc)` from the token check; the real one must not.
2. Add typed result models for each tool (see RQ-02).
3. Keep `extra="forbid"` on every args model. That is what rejects the T-34 canary (`request_approval` with an extra `status: approved`), and the rejection is audited.

## RQ-02: result shapes

The shapes Khaled lists match K3 (`IssueResult`, `RebookResult`, `VoucherLine`) and K5. Two points:

- `get_booking` returns K3 `Booking`, which holds `email` and `passenger_name`. The gateway must strip them itself (C-28 and C-15, gateway side). Khaled's allow-list (DD-98) is a second layer, not the first.
- `search_flights` comes from the third-party MCP server. The gateway drops `remarks` and any unknown field before the result leaves, same as M1 Table 5.

I will define `PolicySearchResult`, `BookingResult`, `FlightsResult`, `CaseFactsResult`, `VoucherResult` and `RebookResult` in K2 so the harness and the gateway test against one definition.

## RQ-03, RQ-08, RQ-26: rebook needs a recorded confirmation

Agreed, and the gateway is where C-17 is enforced. Gap: K3 has `record_rebook_confirmation` but no way to read it back, so the gateway cannot check it. Request to Mansour: add `get_rebook_confirmation(case_id) -> RebookConfirmation | None`, and have `record_rebook_confirmation` take `session_id` (RQ-26). Rules I will enforce:

- The confirmation is for one flight, single use, and expires after 10 minutes.
- `rebook_passenger(flight_id)` must match the confirmed flight; a mismatch is denied.
- The audit event for the rebook stores the confirmation's ID and the `turn_id`, which gives the "links the call to that click and turn" evidence C-17 promises.
- K3's `rebook()` should refuse without a confirmation too (Mansour), so a bug in the gateway does not skip C-17.

## RQ-04: `handoff_to_human`

Table 14 lists `request_approval` and `handoff_to_human` under "Any step" for action mode, and "None" after a handoff or the kill switch. So:

- Action tokens list `handoff_to_human` (DD-66): agreed.
- Q&A tokens cannot (K1) and guests have no case to hand off: agreed (DD-39).
- Once a handoff is open, the token is refused for everything, including a second handoff (C-31, one open handoff per case).

Please read M1's "Always allowed" as "at every step of action mode".

## RQ-05: C-13 wording (DD-47, DD-94)

Approved. Points I checked:

- The per-device count (DD-47) is keyed on a device cookie the attacker controls, so it gives no protection against guessing by itself. The 10-wrong-attempts cap on the code (DD-94) is the real bound, and I treat it that way.
- Arithmetic: 5 codes an hour, 10 guesses each, 1,000,000 codes gives about 0.005% per hour and 0.12% per day per PNR (Khaled's note says about 0.1%). Acceptable under M1's T-1 residual (2 x 5 = 10, Medium).
- The cost is the targeted-delay residual (DD-96), which matches M1's accepted T-36 residual. RQ-27 (staff can send a code) is the right fallback.
- Report: list it as a change from M1 in the control-implementation section and the traceability matrix, with the C-13 wording replaced by "3 attempts per device, 10 per code".

## RQ-06: denied calls are audited

Agreed (DD-40). Additions:

- Bad-token calls are audited too, with `session_id = None` and no claims. Never log the token (C-30).
- Write-ahead (C-33): the audit row is written before the side effect, and the action is refused if the write fails. That applies to denials as well.
- Audit flooding: cap audit rows per session and per source address, and alert on the rate (C-25), so repeated denied calls cannot fill the table.
- `AuditEvent.args` holds model-written text such as `reason`. The dashboard masks it (C-36); the writer stores it as is.

## RQ-25: replay check on `jti`

Agreed to key on `jti`, with one correction to the K1 docstring ("replay (jti)"). The harness attaches the same token to every call in a session, for up to 30 minutes, so a single-use check would break the product. I will use `jti` for:

- revocation: handoff, kill switch and session end add the `jti` to a deny set (C-22);
- audit linkage (C-24 "token ID");
- per-token counters (calls per turn, approval requests).

Replay protection itself comes from the session binding, expiry (K1), and the gateway being reachable only from the harness network. Khaled's strict base64 (DD-105) is fine and keeps `jti` the only identity.

## Observations on Khaled's decisions

- DD-24 (MCP descriptions never reach the model): agreed. It removes the T-10 path.
- DD-31: accepted once `reason` is a closed enum (RQ-01).
- DD-66: accepted.
- DD-98: good defence in depth. It does not replace the gateway-side C-28 work.
