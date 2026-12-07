# Tool gateway (4.1). Owner: Omar Khalil

`Gateway.call(ToolCallRequest) -> ToolCallResponse` implements K2. Pipeline, in order: token (K1) -> per-token call cap -> kill switch -> revoked token or open handoff -> tool allow-list and mode -> argument validation -> case/PNR match -> step gate (M1 Table 14) -> write-ahead audit row -> tool -> outcome row.

- `audit.py`: hash-chained log; `append` raises when the write fails and the gateway then refuses the action (C-24, C-33).
- `d5.py`: approvals, handoffs, kill switch, revoked tokens. The gateway only reads decisions; `decide` is the dashboard's write path (C-8, C-35).
- Every result is built from allow-listed fields (C-28). Denial reasons come from `DenyReason` only.

`app.py`: `POST /v1/tool-calls` (16 KB body cap, fixed 400 for malformed bodies, no docs routes).

Not yet done: Postgres-backed audit and D5 (insert-only role, Rinal's K8 role), alert feed (C-25), audit-flood cap for calls with no valid token (needs the source address; belongs at the proxy).
