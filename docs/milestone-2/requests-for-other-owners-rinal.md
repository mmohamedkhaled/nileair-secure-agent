# Requests for other owners: Rinal's slice

Owner: Rinal Mohamed (Platform & DevSecOps). Covers Compose, database roles, secrets, the parser sandbox, CI gates, the SBOM and AI-BOM, the model checksum loader and alerting.

This page has two parts:

- **Answers:** replies to what Khaled (RQ-nn) and Ganna (RG-nn) asked of this slice. Owners update the status column in their own files after checking each answer.
- **Requests:** what this slice now needs from others.

Everything referenced is on the branch `rinal/platform-devsecops`.

## Answers to Mohamed Khaled

| ID | Request (short) | Answer | Status |
|---|---|---|---|
| RQ-17 | Lock and SBOM the new dependencies | Done. `uv.lock` pins every direct and transitive package with hashes, and `requirements/runtime.txt` and `dev.txt` are exported from it. Locked: `anthropic` 2.14.0 (Apache-2.0, accepted by the licence gate), `fastapi` 0.165.0, `jinja2` 3.1.6, plus `uvicorn`, `python-multipart` and `httpx` (dev). The 7-day release cooldown answers your note on `anthropic` 2.12.0's age. `httpx2-jsfetch` is kept out of the lock (RL-02). The SBOM job lists all of them. | Done, 7 Dec |
| RQ-18 | Provider spend caps | Not yet: it is a manual Console step, written up step by step in [the runbook](runbook-monitoring-and-incidents.md#provider-spend-caps). It needs whoever administers the Anthropic account. K8 already uses two separate keys, one for the agent and one for the extractor. | Open: needs the account admin |
| RQ-19 | Ruff first-party packages | Done: `[tool.ruff] src = ["packages", "services"]`. The 35 files whose import order changed are re-sorted in one commit (da36530). | Done, 7 Dec |
| RQ-20 | `ruff format --check` in CI | Done: step "Format (ruff format --check, RQ-20)". 9 files reformatted in da36530. | Done, 7 Dec |
| RQ-21 | JUnit XML as an artifact | Done. pytest writes JUnit XML, which is uploaded as `junit-verification-evidence`. Every `record_property` value (threat, canary, controls, expected, observed) is also listed in the job summary (`infra/ci/junit_summary.py`). | Done, 7 Dec |
| RQ-22 | A database role for the harness (D3) | Done: role `svc_harness`, with read and write on schema `d3_memory` only. Its password secret `db_svc_harness` is mounted into the web app container, which hosts the harness in process (K8 `HOSTED_IN`). Per-case isolation needs row-level security on your memory table (request R-02 below). | Done, 7 Dec (RLS: R-02) |
| RQ-23 | Signing key to the web app only, public key to the gateway only | Done in K8 `SECRET_MOUNTS` and in Compose. `token_signing.key` goes to `svc-webapp` only and `token_signing.pub` to `svc-gateway` only. Tested in `tests/contracts/test_runtime.py` and `tests/infra/test_compose.py`. Read it with `contracts.runtime.read_secret(Secret.TOKEN_SIGNING_KEY)`: the path comes from `NILEAIR_SECRETS_DIR`, so `NILEAIR_TOKEN_PRIVATE_KEY_FILE` can point there or be dropped. | Done, 7 Dec |
| RQ-24 | Real client IP from the proxy, trusted only from the proxy | Done. The nginx proxy (fixed address 172.30.0.10 on the `edge` network) sets `X-Forwarded-For` to `$remote_addr`, replacing anything the client sent. The web app runs `uvicorn --proxy-headers --forwarded-allow-ips 172.30.0.10`, so it trusts the header from nobody else. The proxy also applies a per-IP limit of 10 requests/s, burst 20 (C-14). | Done, 7 Dec |
| RQ-28 | One worker; 16 KB body limit at the proxy | Done: the web app runs one uvicorn worker. nginx caps bodies at 16 KB, except `/receipts` at 2 MB (receipt uploads, Ganna's PR). Schema `webapp_state` (read and write for `svc_webapp`) is ready for when the limit stores move to Postgres. | Done, 7 Dec |

## Answers to Ganna

| ID | Request (short) | Answer | Status |
|---|---|---|---|
| RG-17 | Tesseract with Arabic in the sandbox | Done: `infra/sandbox/Dockerfile` installs `tesseract-ocr` with `eng` and `ara`. Verified inside the built image. The CI runner does not install it, so your marked real-OCR tests skip there as designed; they run in the sandbox image's `verify` target. | Done, 7 Dec |
| RG-18 | Postgres 16 + pgvector and the roles | Done. Image `pgvector/pgvector:0.8.7-pg16-trixie`, pinned by digest. Roles (`infra/postgres/init/10-roles.sh`): `svc_intake` reads and writes D1, D2 and D9; `svc_retrieval` reads D4 and D9; `ci_pipeline` is the only role that writes D4. Checked live: retrieval cannot write D4, and other roles cannot see these schemas at all. Create your tables as `nileair_admin` (the default privileges then apply), or ask me. | Done, 7 Dec |
| RG-19 | Parser-sandbox container | Done, with your inbox and outbox design, written into K8 (`contracts.runtime` docstring). <br>• Intake writes `<job>.pdf` and then `<job>.json` (the request) to the inbox. <br>• The sandbox answers with `<job>.json` in the outbox, or with `<job>.failed` containing one fixed reason: `bad_request`, `timeout`, `crashed` or `bad_output`. <br>• Job IDs match `^[A-Za-z0-9_-]{8,64}$`. <br>• Container limits: no network, read-only root, no capabilities, uid 10001, CPU, memory and pids limits, rlimits per job, no database role and no secrets. CI's isolation probe checks all of these. <br>• T-29 runs inside the image in CI as soon as `tests/verification/test_T29_parser_sandbox.py` exists. | Done, 7 Dec (runner: R-05) |
| RG-20 | Admit and lock your dependencies | Ready to do when your PRs merge. The lock is regenerated from `pyproject.toml` (`infra/scripts/lock.sh`), and admission runs on the PR. `psycopg` and `pgvector` are needed by `svc-alerts` too. I agree with not using PyMuPDF: the licence gate would reject AGPL. | Waiting on your PRs (R-06) |
| RG-21 | Policy ingest in CI | Done: job "policy ingest check (C-19, RG-21)". It runs your ingest command in check mode once it exists (`hashFiles` guard), and becomes a write step to D4 as `ci_pipeline` when pgvector is live. | Done, 7 Dec |
| RG-22 | Model loader interface | Done, as you assumed: `supplychain.models.load_model(repo_id, revision, sha256, *, cache_dir=None, fetch=None) -> Path`. <br>• Use the pin `supplychain.models.EMBEDDER`: revision `5c38ec7c…`, and the SHA-256 of every file, not only the weights. <br>• Only `*.json`, `*.txt` and `*.safetensors` are allowed; the safetensors header is checked; a moving or short revision is refused. <br>• It raises `ModelIntegrityError` and leaves nothing behind. <br>• Tests: `supplychain.testing.fake_fetch` gives a deterministic fake without a download. | Done, 7 Dec |
| RG-23 | Format the alerting reads | Your format, unchanged: one JSON object per line, with `event: "intake.hidden_text_flag"`, `case_id`, `sha256` (64 lowercase hex) and `at` (ISO 8601 with time zone). <br>• Every other field is ignored, and a malformed line is dropped. <br>• No document text ever reaches an alert. <br>• Where the file lives: request R-05 below. | Done, 7 Dec |
| RG-25 | Pin `opentelemetry-api` | Done: the lock has 1.45.2, and the 7-day cooldown keeps 1.46.0 out (RL-03). Your `<1.46` line in `pyproject.toml` can be removed after the lock reaches `main`, or kept as a guard (it does no harm). | Done, 7 Dec |
| RG-27 | gitleaks 403 on PRs | Done, without adding `pull-requests: read`. gitleaks now runs as a checksum-verified binary over the whole history, with no API call (RL-06). | Done, 7 Dec |

## Requests from this slice

| ID | To | Request | Why | Status |
|---|---|---|---|---|
| R-01 | Every service owner | Add `services/<pkg>/main.py` exposing `app` (FastAPI). Compose starts every app service as `uvicorn <pkg>.main:app` (see `infra/README.md`, "Service entrypoints"). Read configuration only through `contracts.runtime` (`Env`, `read_secret`, `database_conninfo`). | Until each file exists, `docker compose --profile app up` cannot start that service. The platform services (Postgres, Mailpit, the sandbox) and `svc-alerts` already run. | Open |
| R-02 | Khaled | In your D3 migration, enable row-level security on the memory table so `svc_harness` sees only the current case (for example a policy on `case_id = current_setting('nileair.case_id')`). | M1 Table 13 says the harness reads its own case only. The schema grant cannot express that, so RLS must. | Open |
| R-03 | Mansour and Khalil | In the migration that creates the D5 decisions table, add `REVOKE INSERT, UPDATE, DELETE ON <table> FROM svc_gateway`. | The gateway files requests and the dashboard writes decisions (C-8, C-35, T-34). The schema-wide grant gives both roles write access, so the decisions table must take it back from the gateway. | Open |
| R-04 | Khalil | Expose the K6 hash as a public function (for example `contracts.audit.event_hash`) and use it in `AuditLog`. | `alerts.audit_head.event_hash` copies your formula. A change on one side only would make every chain check fail. `tests/alerts/test_alerts.py` catches it, but one shared function prevents it. | Open |
| R-05 | Ganna | (a) Call the sandbox through the K8 inbox and outbox protocol (an intake `SandboxRunner`) instead of running the parser in process. (b) Append the hidden-text events to `/events/intake.jsonl` on a volume `intake-events`. I will mount it read-only into `svc-alerts` with `--intake-events`. | (a) closes T-29 for real and lets CI run your T-29 test inside the sandbox. (b) connects the hidden-text alert. | Open |
| R-06 | Ganna | Tell me when your intake and retrieval PRs are ready to merge. I will relock (RG-20), update the SBOM and the supply-chain inventory, and record the admission rows. | The lock and the inventory must match what is merged. | Open |
| R-07 | Mansour | Give `svc-alerts` the day's voucher total in cents across all cases: a K3 method or a read-only view on D4.2 that `svc_alerts` may SELECT. | Feeds the spend-80 and spend-100 alerts (BO-5). Until it exists, spend alerts do not fire in Compose. | Open |
| R-08 | Mansour | Confirm your GitHub username is `Hamdy1337`. | `.github/CODEOWNERS` names it for `policy/` and your services. A wrong name means your review is never requested. | Open |
| R-09 | Khaled (repository admin) | Run `infra/github/protect-main.sh mmohamedkhaled/trustbound-agent` once, logged in as the admin. | It sets branch protection on `main`, with the required checks and code-owner review (C-19), and creates the `ai-assisted` label. I have write access only. | Open |
| R-10 | Whoever administers the Anthropic account | Set the spend limits (RQ-18) following the runbook, and fill in the table there. | C-14's last line of defence. | Open |
| R-11 | Everyone | During the Week 13 advisory drill, answer "are we affected?" for your slice within 4 hours, using the table in [the remediation log](supply-chain-remediation-log.md#advisory-drill-week-13). | Work plan: Rinal leads, each owner answers for their slice. | When issued |
