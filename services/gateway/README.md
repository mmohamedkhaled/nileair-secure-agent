# Tool gateway (4.1). Owner: Omar Khalil

`Gateway.call(ToolCallRequest) -> ToolCallResponse` implements K2. Pipeline, in order: token (K1) -> per-token call cap -> kill switch -> revoked token or open handoff -> tool allow-list and mode -> argument validation -> case/PNR match -> step gate (M1 Table 14) -> write-ahead audit row -> tool -> outcome row.

- `audit.py`: hash-chained log; `append` raises when the write fails and the gateway then refuses the action (C-24, C-33).
- `d5.py`: approvals, handoffs, kill switch, revoked tokens. The gateway only reads decisions; `decide` is the dashboard's write path (C-8, C-35).
- Every result is built from allow-listed fields (C-28). Denial reasons come from `DenyReason` only.

`app.py`: `POST /v1/tool-calls` (16 KB body cap, fixed 400 for malformed bodies, no docs routes).

`main.py`: the running service keeps the audit log (`audit_pg.py`) and D5 (`d5_pg.py`) in Postgres. Its database role can add and read audit rows but not change them, and it cannot write decisions or the kill switch. The in-memory versions are for tests. Alerts (C-25) are raised by `services/alerts`, which reads the audit log.

Not done here: an audit-flood cap for calls with no valid token. It needs the source address, which the gateway does not see. The nginx proxy limits requests per address in front of the web app.
