# Staff dashboard (process 5)

Owner: Mohamed Mansour. Controls: C-11, C-12, C-18, C-22 (button), C-35 (decision records), C-36, plus C-24 (every staff action and read logged).

| Page | Who | What |
|---|---|---|
| `/login` | everyone | Staff ID, password (scrypt) and a TOTP code; 5 failures → 15-minute wait, never a permanent lockout |
| `/cases` | CS: assigned cases; supervisors: all, PII masked | Case list |
| `/cases/{id}` | assigned CS, supervisors | NileAir's records first, then flagged receipts (images only; approve, optionally at a lower amount, or decline with a reason code), actions, agent requests and the conversation (collapsed, labelled unverified) |
| `/approvals` | supervisors | Facts first; the agent's reason last, collapsed, "Agent-written, unverified"; decision written as a K6 `ApprovalDecision` with the session's staff ID |
| `/kill` | supervisors | Kill switch with a reason (K6 `KillSwitch`) |
| `/audit` | CS: rows of their cases; supervisors: all | Masked until a supervisor gives a reason (15 minutes); chain check shown |
| `/ops` | all staff | Flight-ops cancellations held by C-21 |

Every page: CSP `default-src 'none'` with no script at all, no framing, anti-forgery tokens on every POST, HttpOnly SameSite=Strict cookies, 8-hour sessions with a 30-minute idle timeout. Each read is written to the audit log **before** the page is shown; if that write fails, nothing is shown.

## Running it

```bash
python -m staff.demo                                   # the Dec 10 demo: one process, seeded story, 127.0.0.1:8081
python -m staff.accounts add SUP-01 "Hossam Fathy" supervisor   # real accounts, into the staff_accounts.json secret
uvicorn staff.main:app                                  # Compose entrypoint (R-01)
```

## Status

- Tested with Khalil's real D5 and audit log (`tests/staff/`, `tests/verification/test_T17_*`, `T18`, `T35`).
- D5 and D6 are in-memory objects today, so in Compose the dashboard container cannot yet share them with the gateway container. `staff.demo` runs them in one process. Postgres versions: `sql/001_d5_dashboard.sql` (decisions, kill switch, assignments, with the R-03 REVOKE).
- Ganna's receipt review (RG-12) and Khaled's D3 transcripts plug in through the Protocols in `app.py`; both are optional and tested with stand-ins.
