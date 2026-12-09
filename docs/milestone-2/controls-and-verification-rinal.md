# Controls, verification and threat-model revision: platform and DevSecOps (Rinal)

Scope: Compose and the networks, Postgres and the database roles, secrets, the edge proxy, the parser sandbox, the CI gates and supply chain, the SBOM and AI-BOM, and svc-alerts with the audit-head export. This page feeds report sections 1 (threat-model revision, half a page), 2 (control implementation) and 3 (verification). The matrix rows for these controls are filled in (list at the end).

Evidence: CI run 48299442645 on `main` (commit cd03982, 9 Dec 2026). All seven jobs are green and the test run had **1,112 passed**. The tests below run in CI against a real Postgres service (pgvector 0.8.7, PostgreSQL 16) and inside the real sandbox image, not only on fakes. A full local Compose run (`infra/scripts/e2e.sh`, Ollama models) passed 12/12 checks on 9 Dec.

## 1. Threat-model revision (this slice)

### Diagram changes

| Flow or element | M1 | M2 | Why |
|---|---|---|---|
| Stores D1–D6 | One database, roles implied | One Postgres, one schema per store, one login role per service with only the grants it needs. Postgres has no published port. | Keeps a compromised service inside its own store (K8 roles; `test_db_roles_match_k8`). |
| D6 audit → outside the gateway | "Hash-chain head exported" | svc-alerts recomputes the chain and writes the head to `alerts_state.audit_heads`. Only `svc_alerts` has INSERT there; the gateway has no grant. | C-33 made concrete: a truncated or rebuilt log no longer matches the exported head. |
| Process 2 parser | "Separate container" | The parser runs in `parser-sandbox` (no network, read-only root, no capabilities, 1.5 GB, 1 CPU, 64 processes). Each job's parser child is also confined by Landlock to its own upload and its own temporary folder. | One hostile file can no longer read or forge another job's result inside the same container (`test_a_hostile_parser_cannot_touch_other_jobs`). |
| Model files → retrieval, intake, policy-ingest | Model loaded by the service | A one-shot `model-fetch` job downloads the pinned model through the checksum loader into the `models` volume. It is the only writer, has no secret and no database, and is on the egress network alone. The services read the volume. | The services that use the model need no Hugging Face access. Torch comes from the CPU-only index, so 19 CUDA and Triton packages left the trusted code (RL-13). |
| Internet egress | Agent reaches the provider | Only svc-webapp (agent), svc-intake (extractor) and `model-fetch` reach the internet. The provider is named by `NILEAIR_LLM_PROVIDER`; Compose defaults to Z.AI. | Fewer services that could send data out (`test_only_webapp_intake_and_the_model_fetch_job_reach_the_internet`). |
| Edge → web app | Proxy in front | nginx: 10 requests/s per IP with a burst of 20, 20 connections per IP, 16 KB bodies (2 MB for receipt uploads). It sets `X-Forwarded-For`, and the web app trusts it from the proxy's fixed address only. | C-14 made concrete. It is also the per-source cap Khalil's T-38 residual asked for. |

No trust boundary moved. The `model-fetch` job is a new process inside the build zone (TB-15), and it has fewer privileges than any service.

### Proposed new threat (rating to be set with the Product Owner)

**T-40 Alert noise hides a real alert** (Repudiation and Denial of service; TB-8). An attacker who can cause refused tool calls or hidden-text flags sends many of them, so supervisors stop reading the mailbox before the real event arrives. Likelihood and impact: not yet rated. Controls already in place: each rule fires once per window per key (for example one `rejected-calls-session` per session in 10 minutes); the system-wide `rejected-calls` rule (30 in 10 minutes) is CRITICAL, so a flood becomes one high-severity alert, not many low ones; alerts carry IDs and counts, never event text. Residual: the thresholds are first settings, to tune on demo data.

### Assumptions that implementation corrected

1. **"No database role" was not enough isolation for the parser.** M1's C-29 separates the parser from the network and the database, but all jobs share one container. A parser exploit could have rewritten a neighbour's result. Landlock in each child closes that gap on Linux 5.13 and later. On an older kernel the worker logs that Landlock is missing and runs with container isolation only.
2. **The daily spend alert needs the ledger, not the gateway.** M1 placed spend in the alerts' event feed. The real total lives in K3's ledger, so svc-alerts reads only the view `d42_ledger.daily_agent_totals` (no row-level access) for spend-80 and spend-100.
3. **Branch protection is a setting, not code.** C-19's two-reviewer workflow exists and is tested, but GitHub enforces it only once an admin applies branch protection. I have write access only (R-09, open).
4. **Provider spend caps are a console step.** C-14's last line of defence cannot be set from the repository (R-10, open).

## 2. Control implementation

| Control | Where | How it holds |
|---|---|---|
| **C-14** Consumption caps (platform part) | `infra/nginx/nginx.conf`, `services/alerts/` | Per-IP rate and connection limits and body-size caps at the proxy, as above. Spend alerts at 80 % and 100 % of the $5,000 daily agent cap (`contracts.core_services.DAILY_CAP_CENTS`), read from the ledger view, each once a day. The harness and gateway limits (8 calls per turn, per-case budget, 200 calls per token) belong to Khaled and Khalil. |
| **C-19** Policy changes | `.github/workflows/policy-review.yml`, `infra/ci/policy_review.py`, `.github/CODEOWNERS`, `infra/github/protect-main.sh` | A PR touching `policy/` needs two approvals from people other than the author, on the current head commit. The job summary lists every changed amount. Only the CI identity may write the policy index (`test_only_ci_writes_the_policy_index`). Branch protection is scripted but not yet applied (R-09). |
| **C-20** Supply chain | `uv.lock` + `requirements/*.txt`, `infra/scripts/lock.sh`, `packages/supplychain/`, `.github/workflows/ci.yml` | Hash-pinned lock with a 7-day cooldown (`exclude-newer`); `lock.sh --check` fails if lock and exports differ. Every action is pinned to a commit SHA and every image to a digest (`supplychain.pins`). The model is pinned by revision and the SHA-256 of every file, safetensors only, with ModelScan in CI. OSV-Scanner runs on the lock, Trivy on the repository and on all three images. CycloneDX 1.6 SBOMs cover **both** installed environments, runtime and embeddings, alongside the AI-BOM and image BOM. All are schema-validated, and the licence gate fails on GPL or AGPL in either environment (RL-14; CI run 48325606305). |
| **C-25** Alerts to supervisors | `services/alerts/engine.py`, `runner.py`; runbook | Rules: `hidden-text` and `hidden-text-burst`, `rejected-calls-session` and `rejected-calls`, voucher rate, approval and handoff volume, spend-80 and spend-100, `audit-chain-broken`. Each fires once per window per key. Alerts go to the JSON log and, through Mailpit, to the supervisors' mailbox, each with a link to its runbook section. They carry IDs and counts only, never event text. |
| **C-27** Admission rule | `packages/supplychain/admission.py`, PR template | On every PR, each newly added package must exist on PyPI. A young lookalike of a popular name (Damerau-Levenshtein, separator tricks) is refused, and an old lookalike gets REVIEW. The PR template asks for the admission table and whether an AI assistant suggested the package. |
| **C-29** Parser sandbox | `infra/sandbox/Dockerfile`, `worker.py`, Compose `parser-sandbox` | `network_mode: none`, read-only root, `cap_drop: ALL`, `no-new-privileges`, non-root, memory, CPU and process limits, no secret, no database role. Each job's child runs in its own process group with a private temporary folder, under Landlock: read-only system paths, its own upload and folder writable, nothing else. On timeout the whole group is killed. The worker answers each job once, atomically, with a fixed failure reason. |
| **C-33** Head export (platform part) | `services/alerts/audit_head.py`, `runner.py`, `infra/postgres/init/10-roles.sh` | svc-alerts recomputes every hash with the shared K6 formula (`contracts.audit.event_hash`), checks each link, and checks that the chain still holds the last exported head at its sequence number. It then exports the new head. `d6_audit.events` refuses UPDATE, DELETE and TRUNCATE for every role. Any failure is one CRITICAL `audit-chain-broken` alert. Write-ahead writes are Khalil's. |
| **C-38** Secret scoping | `packages/contracts/runtime.py` (`SECRET_MOUNTS`), `infra/compose.yaml`, `.dockerignore`, gitleaks | Each Docker secret is mounted only into the services K8 names; Postgres holds only database passwords. `./secrets` is gitignored, and `.dockerignore` is an allow-list, so no secret enters an image. gitleaks scans the whole history on every push, with one narrow allowlist for model SHA pins. |

## 3. Verification

The verification tests record threat, controls, canary, expected and observed through `record_property`, so the JUnit XML artifact holds the evidence.

| Threat | Test | Canary | Expected | Observed |
|---|---|---|---|---|
| T-20 Typosquat or swapped model | `tests/verification/test_T20_typosquat_or_swapped_model.py` | Model weights with one byte changed; a lookalike package name | Both refused; nothing left in the cache | As expected. Pass (CI 48299442645). Real download in the CI model job: 10 files, every hash matches |
| T-23 Slopsquatted dependency | `test_T23_slopsquatted_dependency.py` | A hallucinated package name added to the lock; a freshly registered lookalike | Admission check REFUSES both | As expected. Pass (CI 48299442645) |
| T-24 Unpinned CI action | `test_T24_unpinned_ci_action.py` | A workflow using `actions/checkout@v4` and a Compose image by tag only | Pin check fails on both | As expected. Pass (CI 48299442645). Before RL-01: 4 tag-only refs; after: 0 |
| T-29 Parser exploit | `test_T29_parser_sandbox.py` (2 tests), run inside the sandbox image | A malformed PDF, then a phone photo, through the real worker; network and database probes | No network, no database; the malformed file fails closed and the sandbox keeps serving | As expected. Pass (CI 48299442645, step "T-29 canary inside the sandbox") |
| T-29 Parser exploit (child confinement) | `tests/infra/test_sandbox_confinement.py`, in the sandbox image | A hostile parser that tries to forge another job's result, read another upload and list the inbox | `PermissionError` on all three; its own folder stays writable | As expected. Pass (CI 48280781217, then 48299442645 on `main`) |
| T-33 Log truncated or edited (head export) | `tests/alerts/test_alerts.py::test_an_edited_or_truncated_log_raises_a_critical_alert_once`; `tests/infra/test_alerts_postgres.py::test_alerts_read_the_real_audit_log_and_catch_tampering`, `::test_the_roles_keep_the_log_append_only` | A row edited; rows removed from the end on real Postgres by a superuser who switches the triggers off; UPDATE and DELETE as the gateway, the alerts role and the superuser | One CRITICAL alert naming the problem; every UPDATE and DELETE refused while the triggers are on | As expected. Pass (CI 48299442645, Postgres service) |
| T-14 Spend exhaustion (alerts) | `test_alerts.py::test_spend_levels_fire_once_a_day`; `test_alerts_postgres.py::test_spend_alerts_read_the_day_total_from_the_view_only` | Day totals passing $4,000, then $5,000; on Postgres, today's agent vouchers mixed with a staff voucher and one from yesterday | spend-80, then spend-100, once each; only today's agent vouchers count, read through the view | As expected. Pass (CI 48299442645) |
| T-31 and rejected calls (alerts) | `test_alerts.py::test_rejected_calls_from_one_session_alert_once`, `::test_approval_flood_is_counted_from_outcome_rows`, `::test_alerts_carry_no_event_text` | 12 voucher calls from a Q&A token; a flood of approval rows; injected text in an event | Exactly one session alert; one volume alert; no event text in any alert | As expected. Pass (CI 48299442645). Also seen live in Mailpit on 9 Dec (CRITICAL `rejected-calls`, HIGH `rejected-calls-session`, HIGH `hidden-text-burst`) |
| T-19 Policy cap raised | `tests/infra/test_policy_review.py` (3 tests); `test_compose.py::test_only_ci_writes_the_policy_index` | Approvals from the author, on an older commit, and withdrawn by a later "changes requested"; a $140 → $400 hotel cap edit | Only fresh approvals from others count; the changed amount is listed | As expected. Pass (CI 48299442645). Not enforced by GitHub until R-09 |
| T-24 / T-30 Secret leakage | `tests/contracts/test_runtime.py`; `test_compose.py::test_secrets_are_mounted_exactly_where_k8_says`; CI job "gitleaks (whole history)" | A realistic fake Anthropic key committed on a scratch branch | Caught by gitleaks; each secret only where K8 says | As expected. Pass (CI 48299442645; RL-05) |

Supporting tests: `tests/infra/test_compose.py` (19 tests: networks, ports, hardening, roles, volumes), `tests/infra/test_sandbox_worker.py`, `tests/supplychain/` (pins, admission, models, BOM, licences).

## 4. Not verified

- **Branch protection (R-09).** `main` had no protection when I checked on 9 Dec. Until an admin runs `infra/github/protect-main.sh`, C-19's two reviewers are a convention, not a control.
- **Provider spend caps (R-10).** Not set in the Z.AI or Anthropic console. The spend alerts warn, but nothing stops the spend.
- **Landlock on the demo laptop.** CI runners have Landlock, and the confinement test passed there. Docker Desktop's VM kernel was not checked separately; the worker logs when Landlock is missing.
- **Alert thresholds.** First settings, not tuned on real traffic.
- **Licence metadata gap.** `pypdfium2` carries no licence in its package metadata, so the gate reports it as "unknown" in both SBOMs, which is not a failure. It is BSD-3-Clause and Apache-2.0 upstream; this was checked by hand, not by the gate (CI run 48325606305).

## Matrix rows filled

T-24 / C-20 and C-38; T-20 / C-20 and C-27; T-23 / C-27 and C-20; T-11 / C-29 (network part); T-29 / C-29 and C-20; T-14 / C-14; T-31 / C-14 and C-25; T-25 / C-20; T-19 / C-19; T-30 / C-38. The T-33 / C-33 row is shared with Khalil; my part is the head export above.
