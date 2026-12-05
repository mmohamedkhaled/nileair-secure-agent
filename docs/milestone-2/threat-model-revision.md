# Threat-model revision: gateway and MCP slice (report section 1, Khalil)

Scope: what building the tool gateway (4.1) and the MCP flight server (4.2) changed in the M1 threat model. Other owners add half a page each for their slices. Revised diagram: [dfd/L2_Process4_Gateway_rev.drawio](dfd/L2_Process4_Gateway_rev.drawio) (flows marked `[M2]`). The PNG export is not regenerated; open the `.drawio` file and export it. Evidence: tests named below, run on fakes only (6 Dec 2026).

## 1. Diagram changes (Level 2, Process 4)

| Flow | M1 | M2 | Why |
|---|---|---|---|
| F4.9 | 4.2 MCP writes rebooking to D4.1 | 4.2 MCP calls 4.3, which writes D4.1 | The MCP server needs no database role. A compromised or fed-bad-data MCP server can no longer write bookings. The trust-boundary crossing of a direct store write is gone. |
| F4.7 | search, rebook | plus the gateway's identity secret and the pinned manifest hash | C-16 made concrete: the server refuses any caller without the secret; the gateway refuses a server whose manifest hash changed. |
| F4.12 | booking data, voucher ID, case state and total | plus the rebook confirmation record | The gateway reads the passenger's click before it allows a rebooking (C-17). |
| F4.26 | decisions | plus kill-switch flag and handoff flag | D5 holds the flags the gateway reads on every call (C-22, C-31). |
| F4.25 | approval items, handoff requests | limits stated: 3 items, one handoff per case | C-31. |
| F4.27 | audit records | attempt row written before the effect | C-33. |

No new process, store or external entity was added, and no trust boundary moved.

## 2. Threat status for the gateway-owned threats

Ratings are unchanged from M1. The tests show the controls hold on fakes; they do not change likelihood or impact.

| Threat | M1 rating | Control tested | Test | M2 status |
|---|---|---|---|---|
| T-2 fake supervisor approval | Critical 25, planned 10 Medium | C-8, C-3 | `test_T02_*` | Holds: nothing issued past $200 without a D5 decision |
| T-6 injected note persists | High 16, planned 8 | C-8 | `test_T06_*` | Holds: a replayed note changes nothing; a real approval works once |
| T-9 unearned vouchers / wrong mode | Critical 25, planned 10 | C-1, C-2 | `test_T09_*` | Holds: Q&A token, lounge type and amount argument all refused |
| T-11 direct MCP call | High 15, planned 5 Low | C-16 | `test_T11_*` | Holds: no/guessed identity refused; changed manifest refused |
| T-26 instruction in tool result | Critical 20, planned 8 | C-28 | `test_T26_*` | Holds: remark and nested text never leave the gateway |
| T-31 handoff/approval flooding | High 12, planned 8 | C-31 | `test_T31_*` | Holds: 3 items, 1 handoff, refusals audited |
| T-34 agent-filed approval read as decision | Critical 20, planned 5 | C-35, C-8 | `test_T34_*` | Holds: extra fields refused; no decision without D5 write |

## 3. New threat

**T-38 Audit-table flooding through the gateway** (D, trust boundary TB-8). An attacker, or a looping model, sends many calls the gateway must refuse, and each refusal writes a row. Likelihood 3 (the gateway is internal and the harness already caps tool calls per turn), impact 2 (disk and alert noise, no data exposure), score 6, Medium.
Controls: 200 calls per token, then one flood row and no more rows (`MAX_CALLS_PER_TOKEN`); arguments truncated at 2,000 characters per row; harness limit of 8 tool calls per turn (C-14).
Residual: calls with no valid token have no per-source cap, because the gateway never sees the address. That cap belongs at the reverse proxy (Rinal). Accepted as Medium until it exists.

## 4. Assumptions in M1 that implementation corrected

1. **"Replay check on the token ID."** One token serves a whole session, so a single-use check would reject the second tool call. `jti` is used for revocation (handoff, kill switch), audit linkage and counters. Replay is limited by the session binding, the 30-minute expiry and the network rule that only the harness reaches the gateway. Residual: a stolen live token is usable until expiry, handoff or kill switch (T-30, already rated Low).
2. **Approval is bound to the case, not to the amount.** An approval item holds only kind, case and reason (C-35), so a supervisor approves "this case may go over $200" and one later `issue_voucher` call then goes through. The amount is still computed by the entitlement engine and bounded by the $5,000 daily cap, so the loss per approval is bounded, but the supervisor does not see the exact total in the item. Recommended fix, not built: the gateway writes the computed pending total into the item as a system field, shown first on the dashboard (C-12). This is a residual risk for T-2 and T-18.
3. **Rebook confirmation is stricter than M1 says.** Single use, same session, same flight, at most 10 minutes old, and the flight must come from a fresh search (same route and cabin, within 48 hours). This closes the case where a confirmation is valid but the model names a different flight.
4. **Fail closed on audit.** If the audit store is down, every action is refused (C-33). That is the intended behaviour, but it makes the audit database a single point of failure for the whole agent. Accepted; the passenger falls back to staff.

## 5. Residual risks found while building

| Risk | Rating | Note |
|---|---|---|
| Handoff is recorded in D5, but K3's case state is not updated by the gateway | Medium | Two sources for "handed off". The gateway checks both, but the dashboard and K3 must agree. Needs Mansour's state machine. |
| Step gate depends on K3's `CaseState` transitions | Medium | If K3 leaves a case in the wrong state, the gate is wrong. The transitions are not yet written down by Mansour. |
| Token revocation and call counters are per process | Low | They live in memory; run one gateway worker until they move to Postgres (same limit as RQ-28). |
| MCP identity is a shared secret held by two containers | Low | M1 already accepts an attacker who holds the gateway's own credentials (T-11 residual). Rinal mounts it into those two services only. |
| MCP is an in-process object in this build | Low | Same methods go behind a network transport later; the tests need re-running then. |

## 6. Not verified

- All seven gateway tests ran on fakes. The run against real services (K3, K4, K5) has not happened.
- The model-level behaviour (T-2, T-26 with the real model) belongs to Khaled's 20-run canaries; the gateway tests only show what happens after the model has already misbehaved.
- The revised diagram was edited as XML and checked to parse; it has not been opened in draw.io, so edge routing may need a nudge.
