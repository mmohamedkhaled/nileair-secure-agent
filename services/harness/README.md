# Agent harness (process 3)

Owner: Mohamed Khaled. The harness runs one passenger turn: it builds the model's context, calls the model, checks each tool call the model proposes, and sends valid calls to the gateway. It has no HTTP server of its own; the web app calls `Harness.run_turn` in process.

| File | What it does |
|---|---|
| `loop.py` | The main loop: model call, tool-call check, limits, handoff to staff |
| `context.py`, `prompt.py`, `tools.py` | Build the context: system prompt, conversation, and tool schemas generated from the shared contract |
| `spotlight.py`, `minimise.py` | Mark untrusted text; keep only allow-listed fields of tool results |
| `memory.py`, `memory_pg.py`, `actions.py` | The last 10 turns of a case, in memory or Postgres, with a record of what the gateway did |
| `budget.py`, `reply_checks.py`, `gateway_client.py` | Token budgets; checks on the final reply; HTTP client for the gateway |

**Security controls**

- The session's capability token is attached here, and removed from any text the model sees (C-30).
- At most 8 tool calls per turn, 3 tool errors in a row, 120 seconds per turn, and a token budget per case. When one is reached, a logged-in case goes to staff (C-14).
- Untrusted text goes in blocks with a random boundary (C-23). This only helps the model; the gateway does the enforcing.
- Personal data is redacted before each model call (C-15). An amount that appears only in this turn's partner text is removed from the reply.

**Test:** `pytest tests/harness`. It needs no API key; the Postgres tests are skipped without a database.
