# Traceability matrix reconciliation (Khalil)

The M2 matrix is [NileAir_Traceability_Matrix_M2.xlsx](../milestone-2/NileAir_Traceability_Matrix_M2.xlsx), a copy of the M1 file. Columns O, P and Q (implementation, test, result) are filled for the rows whose control I implement: C-1, C-3 (gateway half), C-8, C-16, C-28 (gateway half), C-31 and C-35, on threats T-2, T-6, T-9, T-11, T-26, T-31 and T-34. The other owners fill their own rows in the same file; this page is the checklist for merging them. The cached formula values were dropped when the file was saved, so open it in Excel (or press recalculate) once.

## Rows filled (12)

| Threat | Control rows | Test |
|---|---|---|
| T-26 | C-28, C-1, C-8 | `test_T26_instruction_in_tool_result.py` |
| T-9 | C-1, C-3 | `test_T09_unearned_vouchers_or_wrong_mode.py` |
| T-2 | C-8, C-3 | `test_T02_fake_supervisor_approval.py` |
| T-34 | C-35, C-8 | `test_T34_agent_filed_approval_read_as_decision.py` |
| T-11 | C-16 | `test_T11_direct_mcp_call.py` |
| T-31 | C-31 | `test_T31_handoff_and_approval_flooding.py` |
| T-6 | C-8 | `test_T06_injected_note_persists.py` |

Result for all of them reads "Pass on fakes (6 Dec 2026); real-service run pending". The plan needs a second run against the real services (3 Dec in the plan; now overdue) and the result column should then say so. Residual column: I left the M1 planned ratings unchanged. The tests show no reason to move any of them.

## Rows left for others on my threats

| Row | Owner |
|---|---|
| T-26/C-2, T-9/C-2, T-2/C-2 | Mansour (entitlement engine) |
| T-26/C-23 | Khaled |
| T-34/C-18 | Mansour |
| T-11/C-29 | Rinal (sandbox container) |
| T-31/C-7, C-14, C-25 | Ganna, Khaled, Rinal |
| T-6/C-12 | Mansour |

## Changes from M1 to carry into the report

1. **C-13 wording (Khaled, DD-47, DD-94).** "3 attempts per code" becomes "3 attempts per device, and at most 10 wrong attempts per code in total". The T-1 and T-36 rows need the new wording. I approved this in `khalil-review-of-khaled-requests.md`.
2. **Temperature removed (Khaled, DD-01).** M1 says the agent runs at temperature 0.2 and the extractor at 0. The code sends none. Update every place M1 mentions a temperature (I checked only the model-settings paragraph).
3. **C-17 enforcement moved to the gateway (DD-85).** The passenger's click only records the confirmation; the gateway checks it (single use, same session, 10 minutes, same flight, offered by a fresh search). This is stricter than M1 and the C-17 row should say so.
4. **K3 additions (Mansour to confirm).** `RebookConfirmation`, `get_rebook_confirmation`, `session_id` on `record_rebook_confirmation`, `approved` flag on `issue_vouchers`. The `approved` flag is what lets C-8 hold: only the gateway sets it, from D5.
5. **`jti` is not single-use (RQ-25).** M1 and K1 say "replay check on the token ID". One token serves a whole session, so `jti` is used for revocation, audit linkage and counters. Replay is limited by the session binding, the 30-minute expiry and the network rule that only the harness reaches the gateway.
6. **MCP rebooking.** M1 Table 5 lists `rebook_passenger` as an MCP tool. It is: `FlightServer.rebook_passenger` calls K3 `rebook`, and the gateway calls it through the MCP client, so the identity and manifest checks apply to it.

## Open items before the matrix is final

- Other owners' columns O, P, Q (Ganna 7 rows of tests, Mansour, Khaled, Rinal).
- The real-service run of my seven tests, and the Postgres audit sink.
- Control catalog sheet: update the C-13 text, and add "C-22 kill switch enforced in the gateway (`D5.kill`); the dashboard button is Mansour's".
- Supply-chain sheet: Rinal's new dependencies (RQ-17).
