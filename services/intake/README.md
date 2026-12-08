# Intake, quarantine and extractor (DFD process 2)

Owner: Omar Ganna (Data & Retrieval). Design: [design-intake-retrieval-seed.md](../../docs/milestone-2/design-intake-retrieval-seed.md).

Receipts and partner listings are **untrusted documents**. Intake turns a receipt into a validated **case fact**: a type, an amount in USD cents, a date and flags, with **no free text** (C-28). Whatever an attacker writes into a receipt can't become an instruction to the agent, and can't move money past the caps.

## The receipt pipeline

```
web app (session's case + window) ─► submit_receipt
  limits (C-14) ─► raw store ─► parser, in the sandbox (C-29) ─► hidden-text check (C-6)
  ─► visible text ─► redaction (C-15) ─► extractor LLM, no tools (C-4) ─► validator (C-5)
  ─► tamper checks (C-34) ─► case fact (K5) ─► payable_facts / all_facts_for_display
```

| Module | What it does |
|---|---|
| `pipeline.py` | `ReceiptPipeline.submit_receipt(case_id, window, content, known)` |
| `parser/` | The only code that opens an attacker's file. It returns JSON: text layer, visible text, hidden-character count, OCR text, metadata, dHash and a re-encoded preview. It never raises. |
| `runner.py` | Reaches the parser: in process (tests), in a child process with a minimal environment, or in Rinal's no-network sandbox over the inbox and outbox volumes (`SandboxRunner`, production) |
| `events.py` | Hidden-text flags as JSON lines for the alert service (`svc-alerts`) |
| `hidden_text.py` | Layer 1, styling: white, tiny or off-page characters. Layer 2: the text layer compared with OCR. |
| `protect.py` | Redaction that keeps dates, times and amounts (RG-24) |
| `schema.py`, `extractor.py` | The forced JSON schema (numbers, a date, enums, no strings) and the tool-less extractor call |
| `rates.toml`, `rates.py`, `validator.py` | Fixed exchange rates, per-type caps, and the checks that add flags |
| `tamper.py` | Duplicates across cases (SHA-256 and dHash), editor metadata, the review sample |
| `facts_store.py`, `review.py` | The versioned facts store (K5), and the staff review actions (RG-12) |
| `testing.py` | `build_test_pipeline(...)`: a pipeline on fakes, for tests and the demo; `serve_sandbox_jobs(...)`: the sandbox's worker in a thread, for tests without Docker |
| `main.py`, `service.py` | The `svc-intake` entrypoint (`uvicorn intake.main:app`), built from K8: `/healthz`, the internal `POST /v1/receipts` behind the caller key, and partner uploads |
| `client.py`, `wire.py` | `HttpReceiptIntake`, the web app's drop-in client for the receipt door, and the JSON both sides share |

**Any flag means not payable.** Anything that pays reads `payable_facts(case_id)` only.

## Limits

| What | Limit |
|---|---|
| File types | PDF, PNG and JPEG only, by magic bytes |
| Size | 2 MB per receipt |
| Pages | 3 per receipt |
| Uploads per case | 5, counting rejected ones |
| Text sent to the extractor | 8,000 characters |

## Run

```bash
pytest tests/intake tests/verification   # no network, API key or Tesseract needed

# The dual-LLM receipt canary (demo segment), from the repo root.
# Windows (PowerShell or Git Bash):
PYTHONPATH="packages;services;." python -m intake.demo   # add --live for the real extractor
# Linux or macOS:
PYTHONPATH=packages:services:. python -m intake.demo
```

In PowerShell, set the variable first: `$env:PYTHONPATH="packages;services;."`.

Real OCR needs Tesseract installed, with English and Arabic data. The parser command refuses to run in Tesseract mode without it.
