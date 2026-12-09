# Trust-boundary tests

Owner: Khaled. One test, or more, for every trust boundary (TB-n) in the M1 data-flow diagrams. Each test sends a harmless canary across the boundary and checks both sides: what must arrive arrives, and what must be refused is refused.

Each test records five fields with `record` from `evidence.py`: the boundary and its threats, controls, canary, expected and observed. The tests in `tests/verification` record the same fields. CI prints them in the job summary (`infra/ci/junit_summary.py`).

| File | Boundaries |
|---|---|
| `test_tb_web.py` | TB-1 browser to web app, TB-3a passenger turn and token, TB-21 reply text out |
| `test_tb_agent.py` | TB-3b earlier turns, TB-6 policy and partner chunks, TB-7a case facts, TB-7b tool results, TB-7c MCP descriptions, TB-11 model provider |
| `test_tb_intake.py` | TB-2 receipt uploads, TB-4 this case's files, TB-5 facts and chunks into the stores, TB-17 partner rate sheets |
| `test_tb_gateway.py` | TB-8 harness to gateway, TB-9 gateway to MCP, TB-10 email out, TB-14 flight-ops events |
| `test_tb_staff_build.py` | TB-12 staff actions, TB-15 build inputs, TB-16 staff reads |
| `test_attacks_by_part.py` | Attacks on alerts, the audit log (T-38), ops events (T-39), duplicate receipts, web sessions and login, and retrieval |
| `test_coverage_guard.py` | Fails if any boundary or threat in the traceability matrix has no test |

The coverage guard reads `docs/milestone-2/NileAir_Traceability_Matrix_M2.xlsx` and the `record(...)` calls in this folder. When a threat or boundary is added to the matrix, the guard fails until a test covers it. For this reason the boundary and threat arguments of `record` must stay literals.

Run them: `pytest tests/boundaries -q`. They use fakes only: no model, no network, no key.

The same threats on the real model, each run with a fresh canary, are in `tests/live/test_live_canaries.py`. They run only with `pytest --live tests/live`.
