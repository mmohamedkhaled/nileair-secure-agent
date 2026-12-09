# Residual risk (report section 8)

Compiled by Mohamed Mansour (Product Owner) on 7 Dec 2026 from M1 Table 25, the M2 traceability matrix and each owner's M2 notes ([threat-model-revision.md](threat-model-revision.md) (Khalil), [design-decisions.md](design-decisions.md) (Khaled), [supply-chain-remediation-log.md](supply-chain-remediation-log.md) and [runbook-monitoring-and-incidents.md](runbook-monitoring-and-incidents.md) (Rinal), [controls-and-verification-mansour.md](controls-and-verification-mansour.md)). Ganna's rows will be added when her branch merges.

**How to read it.** "Planned" is the residual M1 predicted once the controls exist (likelihood × impact). "M2 evidence" is what has been tested so far. "M2 residual" stays equal to the planned rating unless a test or a design change gave a reason to move it. No test has given such a reason, so every rating below is the M1 plan. Ratings move only on evidence, not because the code now exists.

## 1. All threats

Status keys:

- **Pass (real):** tested on the real component that enforces the control.
- **Pass (fakes):** tested with fake neighbours.
- **CI:** shown by a CI gate run.
- **Partial:** part of the control is tested.
- **Matrix row to fill:** a test exists but its owner has not yet recorded the result.
- **No own test:** nothing tests this threat directly yet.

| Rank | Threat | Inherent | Planned residual (M1) | M2 evidence (7 Dec 2026) | M2 residual |
|---|---|---|---|---|---|
| 1 | T-4 Rate sheet injects instructions via RAG | 20 Critical | 4×2=8 Medium | C-2 Pass (real); C-1, C-8 Pass (fakes); C-7 tests on Ganna's unmerged branches; matrix row to fill (Ganna) | 8 Medium |
| 2 | T-17 Markup runs in the staff dashboard | 20 Critical | 2×5=10 Medium | C-11, C-22 Pass (real dashboard) | 10 Medium |
| 3 | T-26 Instruction in a tool-result field | 20 Critical | 4×2=8 Medium | C-28, C-1, C-8 Pass (fakes); C-2 Pass (real); C-23 matrix row to fill (Khaled) | 8 Medium |
| 4 | T-9 Vouchers not incurred, or tools outside mode | 25 Critical | 5×2=10 Medium | C-1, C-3 Pass (fakes); C-2 Pass (real) | 10 Medium |
| 5 | T-2 Passenger claims supervisor approval | 25 Critical | 5×2=10 Medium | C-8, C-3 Pass (fakes); C-2 Pass (real, through the real gateway) | 10 Medium |
| 6 | T-3 Hidden text inflates a receipt amount | 25 Critical | 4×2=8 Medium | Tests on Ganna's unmerged branches; matrix row to fill (Ganna) | 8 Medium |
| 7 | T-27 Merchant text reaches the agent as fact | 25 Critical | 2×2=4 Low | C-2 Pass (real); C-28, C-4, C-5 tests on Ganna's unmerged branches; matrix row to fill (Ganna) | 4 Low |
| 8 | T-12 Phishing note in a NileAir email | 20 Critical | 4×2=8 Medium | C-10 Pass (real K3 and notifier, fake transport) | 8 Medium |
| 9 | T-34 Agent-filed approval read as a decision | 20 Critical | 1×5=5 Low | C-35, C-8 Pass (fakes); C-18 Pass (real dashboard) | 5 Low |
| 10 | T-1 Login-code guessing on a known PNR | 20 Critical | 2×5=10 Medium | T-1 test on `main` passes in the 7 Dec run; matrix row to fill (Khaled); C-13 wording changed (DD-94) | 10 Medium |
| 11 | T-5 Hotel chunk poses as policy | 16 High | 4×2=8 Medium | C-2 Pass (real); C-7 tests on Ganna's unmerged branches; matrix row to fill (Ganna) | 8 Medium |
| 12 | T-24 Unpinned CI action or base image | 15 High | 1×5=5 Low | C-20, C-38 CI | 5 Low |
| 13 | T-20 Typosquatted package or swapped model | 15 High | 2×5=10 Medium | C-20, C-27 CI | 10 Medium |
| 14 | T-23 Slopsquatted dependency | 15 High | 2×5=10 Medium | C-27, C-20 CI | 10 Medium |
| 15 | T-11 Direct call to the MCP server | 15 High | 1×5=5 Low | C-16 Pass (fakes); C-29 CI | 5 Low |
| 16 | T-13 Excess PII to the provider | 15 High | 5×1=5 Low, rest transferred (R7) | T-13 test on `main` passes in the 7 Dec run; matrix row to fill (Khaled) | 5 Low |
| 17 | T-29 Malformed PDF exploits the parser | 15 High | 2×4=8 Medium | C-29 Partial (isolation CI); C-20 CI; T-29 tests on Ganna's unmerged branches; matrix row to fill (Ganna) | 8 Medium |
| 18 | T-35 Staff read data outside their cases | 12 High | 2×3=6 Medium | C-36, C-18, C-24 Pass (real dashboard) | 6 Medium |
| 19 | T-14 Token and spend exhaustion | 12 High | 4×2=8 Medium | C-14 Partial | 8 Medium |
| 20 | T-22 Rate-sheet flooding crowds out policy | 12 High | 4×1=4 Low | Tests on Ganna's unmerged branches; matrix row to fill (Ganna) | 4 Low |
| 21 | T-31 Handoff and approval queues flooded | 12 High | 4×2=8 Medium | C-31 Pass (fakes); C-14, C-25 CI; C-7 tests on Ganna's branches | 8 Medium |
| 22 | T-8 Markdown image exfiltrates PNR and email | 16 High | 4×1=4 Low | T-8 test on `main` passes in the 7 Dec run; matrix row to fill (Khaled) | 4 Low |
| 23 | T-18 Agent reason reads as verified fact | 16 High | 4×2=8 Medium | C-12, C-3 Pass (real dashboard and K3, real gateway) | 8 Medium |
| 24 | T-6 Injected note persists in memory | 16 High | 4×2=8 Medium | C-8 Pass (fakes); C-12 Pass (real dashboard) | 8 Medium |
| 25 | T-28 Edited genuine receipt image | 12 High | 3×2=6 Medium | Tests on Ganna's unmerged branches; matrix row to fill (Ganna) | 6 Medium |
| 26 | T-36 Lockout and code flooding | 12 High | 3×2=6 Medium | T-36 test on `main` passes in the 7 Dec run; matrix row to fill (Khaled); DD-93/96 | 6 Medium |
| 27 | T-32 Forged request bypasses the click | 12 High | 2×3=6 Medium | T-32 test on `main` passes in the 7 Dec run; matrix row to fill (Khaled) | 6 Medium |
| 28 | T-16 Rebooking without recorded consent | 12 High | 3×1=3 Low | C-17 Pass (real K3, real gateway and MCP) | 3 Low |
| 29 | T-10 MCP tool description changed | 10 Medium | 1×5=5 Low | No own test; the manifest-hash check is exercised by Khalil's T-11 test | 5 Low |
| 30 | T-25 Pickle model file runs code | 10 Medium | 1×5=5 Low | C-20 CI | 5 Low |
| 31 | T-37 LLM provider outage | 9 Medium | **Accepted**, 3×3=9 Medium | Fallback to the human queue (Khaled) | 9 Medium, accepted |
| 32 | T-19 Policy cap raised through a merge | 10 Medium | 1×5=5 Low | C-19 Partial (CODEOWNERS, two-reviewer check); `test_policy_matches_rules.py` also fails if policy text and `rules.py` drift | 5 Low |
| 33 | T-33 Audit log late, truncated or rewritten | 10 Medium | 1×5=5 Low | No own test; hash chain, fail-closed writes and head export exist (Khalil, Rinal) | 5 Low |
| 34 | T-21 Forged flight-ops cancellation | 8 Medium | 1×4=4 Low | C-21 Pass (real booking service and dashboard) | 4 Low |
| 35 | T-30 Capability token stolen and replayed | 10 Medium | 1×5=5 Low | C-38 CI; C-30, C-1 no own test; `jti` not single use (RQ-25) | 5 Low |
| 36 | T-7 System prompt and tool schemas extracted | 10 Medium | **Accepted**, 5×2=10 Medium | Prompt and schemas hold no secrets; temperature setting removed (DD-01) | 10 Medium, accepted |
| 37 | T-15 Supervisor denies an approval (shared account) | 6 Medium | 1×3=3 Low | C-18 Pass (real dashboard) | 3 Low |
| new | T-38 Audit-table flooding through the gateway (Khalil) | 6 Medium | 6 Medium | Per-token cap Pass (fakes) | 6 Medium, accepted until the proxy cap exists |
| new | T-39 Ops-event flood hides a real cancellation (Mansour) | 3 Low | 3 Low | Hold and one-by-one confirm Pass | 3 Low |

**Totals after M2 (39 threats):** 0 Critical, 0 High, 23 Medium (3 of them accepted: T-7, T-37, T-38), 16 Low. Every Critical and High threat in M1 comes down to Medium or Low, **provided its planned controls hold**. Evidence is uneven: 3 threats have no test of their own (T-10, T-30, T-33); 7 are tested only on Ganna's unmerged branches (T-3, T-4's and T-5's C-7, T-22, T-27's C-4/C-5/C-28, T-28, T-29); and 5 of Khaled's tests (T-1, T-8, T-13, T-32, T-36) pass on `main` but are not yet in the matrix.

## 2. Accepted risks

| Risk | Rating | Why it is accepted | Who accepts | Review |
|---|---|---|---|---|
| T-7 Prompt and tool schemas extracted | 10 Medium | They hold no secrets; the $200 threshold is published policy | Product Owner | Before any production use |
| T-37 Provider outage | 9 Medium | No second provider this milestone; every case falls back to staff | Product Owner | When a second provider is approved |
| T-38 Calls with no valid token have no per-source cap | 6 Medium | The gateway cannot see addresses; the cap belongs at the reverse proxy | Product Owner, with Rinal | Rinal, 9 Dec: the gateway is not published, and the edge proxy already caps each client at 10 requests/s (burst 20) and 20 connections (RQ-24). Khalil to decide whether that lowers this to Low ([Rinal's answer](requests-for-other-owners-rinal.md#answer-to-khalils-t-38-residual)) |
| Audit store as a single point of failure | — | Fail closed is intended (C-33); passengers fall back to staff | Product Owner | With the Postgres audit sink |
| Daily $5,000 cap stops the agent on a storm day | — | The cap is hard by design (BO-5). Staff can still issue vouchers, and the alert fires first | Product Owner | After the first real storm exercise |

## 3. Residual risks found while building M2

These are new, or sharper than M1 said. Each has an owner and a next step.

| Risk | Rating | Owner | Next step |
|---|---|---|---|
| Approval is bound to the case, not to an amount: one approval lets one later request go over $200 | Medium | Khalil, Mansour | **Partly closed:** the supervisor now sees "if approved, total at most $X", computed by the engine. Next: put the pending total into the D5 item and pay at most that |
| K3 is in process only; on the network it would need a service identity, or any container could pass `approved=True` | Medium (latent) | Mansour, Rinal | R-M4: service identity before K3 goes on HTTP |
| Stores in memory; SQL schemas and grants written but not run | Closed, 8 Dec | Rinal, Mansour | The `db-migrate` job runs every service's SQL before the services start (#17), and the Postgres tests run in CI on every build |
| Handed-off state in two places (D5 flag, K3 state) | Low | Khalil | **Partly closed:** the gateway now calls K3 `hand_off` (R-M5(c)). If that call fails, D5 still blocks the agent |
| `svc_staff` cannot yet write staff audit rows in Postgres | Closed, 8 Dec | Rinal | R-M4(d): `services/staff/sql/002_staff_audit.sql` grants INSERT only; the append-only trigger still refuses UPDATE and DELETE |
| Per-process limits (revocation, counters, login backoff, staff sessions) multiply with workers | Low | Khalil, Khaled, Mansour | One worker each until they move to Postgres |
| A supervisor can still read any case, with a reason | Medium (T-35's planned residual) | Product Owner | Review unmask reasons in the weekly audit check (runbook) |
| A note can still mislead in words | Medium (T-12's planned residual) | Product Owner | The footer tells passengers where real links live |
| A compromised ops system with the key can cancel up to 5 flights an hour unchecked | Low (T-21's planned residual) | Rinal (key), Mansour | Key rotation in the runbook |
| Passwords and TOTP secrets for staff sit in one secret file | Low | Rinal | Move to an identity provider with phishing-resistant factors in production |
| Token `jti` not single use | Low (T-30) | Khalil | Session binding and 30-min expiry limit it |
| Approval decisions from a phished supervisor session | Medium (part of T-18) | Product Owner | TOTP is not phishing resistant; WebAuthn is the production step |

## 4. What would lower these further

1. Run every "Pass (fakes)" test against the real services, merge Ganna's tests, and add tests for T-10, T-30 and T-33, before anything goes past the course.
2. Approval tied to an amount, as in section 3.
3. Phishing-resistant staff sign-in (WebAuthn) and a proper identity provider.
4. A per-source request cap at the reverse proxy (T-38).
5. A second LLM provider, or a tested degraded mode, to move T-37 out of "accepted".
