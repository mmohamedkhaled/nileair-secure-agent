# Platform: Compose, database roles, secrets, parser sandbox (K8)

Owner: Rinal Mohamed (Platform & DevSecOps). The contract is [`packages/contracts/runtime.py`](../packages/contracts/runtime.py) (K8); this folder implements it, and [`tests/infra/`](../tests/infra/) checks that the two agree.

## Quick start

```bash
infra/scripts/make-secrets.sh                              # ./secrets, gitignored; never overwrites
docker compose -f infra/compose.yaml up -d                 # Postgres 16 + pgvector, Mailpit, parser sandbox
docker compose -f infra/compose.yaml --profile app up -d   # plus the services, except svc-mcp (see "Service entrypoints")
```

- Mailpit UI: <http://127.0.0.1:8025> (this machine only). All email goes here; nothing leaves the sandbox.
- Passenger web app: <http://localhost:8080> through the proxy. Staff dashboard: <http://127.0.0.1:8081> (this machine only).
- Both this-machine-only ports go through `ops-proxy` (nginx, `nginx/ops.conf`). Docker publishes no port for a container whose networks are all internal, so svc-staff and Mailpit cannot publish their own. The forwarder holds no secret and shares one internal network with each of them.
- Postgres is not published. Use `docker exec -u postgres nileair-postgres-1 psql -d nileair`.
- To start again from an empty database: `docker compose -f infra/compose.yaml down -v`.

## Layout

| Path | What it is |
|---|---|
| `compose.yaml` | Every container, network, volume and secret |
| `docker/Dockerfile.service` | The one image template every Python service builds from (`SERVICE` build arg) |
| `docker/entrypoint.sh` | Loads `ANTHROPIC_API_KEY` from its secret file just before `exec` |
| `sandbox/Dockerfile`, `sandbox/worker.py` | Parser sandbox (C-29): Tesseract (eng, ara) and intake's parser, no network |
| `postgres/init/10-roles.sh` | Roles, schemas, grants, append-only audit table; runs on first start |
| `nginx/nginx.conf` | Reverse proxy in front of the web app (real client IP, body limits, per-IP rate limit) |
| `scripts/make-secrets.sh` | Creates every secret file |
| `scripts/lock.sh` | Regenerates the hash-pinned lock and requirements, `embeddings.txt` included (`--check` in CI) |
| `scripts/demo-supply-chain.sh` | Demo segment 6: the pin check before and after, the T-20/T-23/T-24 canaries, the AI-BOM (no Docker, no network) |

## Secrets (C-38)

Every secret is a file under `/run/secrets` in a container (`./secrets` locally). Read one with `contracts.runtime.read_secret(name)`. `SECRET_MOUNTS` in K8 lists which services may see each one, and `tests/infra/test_compose.py` fails if Compose mounts a secret anywhere else.

| Secret | Mounted into |
|---|---|
| `token_signing.key` | svc-webapp only (it alone mints K1 tokens) |
| `token_signing.pub` | svc-gateway only |
| `anthropic_agent_api_key` | svc-webapp (the harness runs inside it) |
| `anthropic_extractor_api_key` | svc-intake only |
| `mcp_gateway_identity` | svc-gateway and svc-mcp (C-16) |
| `db_<role>` | that service only (and Postgres, which sets the password at first start) |

The API keys are never in an environment variable in Compose, `.env` or an image: Compose sets `ANTHROPIC_API_KEY_FILE`, and the entrypoint exports the key into the service process alone. **Each key belongs to its own Anthropic project with a monthly spend cap** (C-14, RQ-18): see the [incident runbook](../docs/milestone-2/runbook-monitoring-and-incidents.md#provider-spend-caps).

Rotation: `infra/scripts/make-secrets.sh --rotate`, then `docker compose ... up -d --force-recreate`. Rotating database passwords also needs `ALTER ROLE ... PASSWORD` (the init script runs only once).

## Database roles (M1 Table 13)

One `LOGIN` role per service, named by `contracts.runtime.db_role`. Schemas are owned by `nileair_admin` (no login). **Create your tables in a migration that runs as `nileair_admin`** (`SET ROLE nileair_admin;`); the default privileges then grant exactly this:

| Schema (store) | Read and write | Read only |
|---|---|---|
| `d1_documents` (D1) | svc_intake | |
| `d2_facts` (D2) | svc_intake | svc_gateway |
| `d3_memory` (D3) | svc_harness (*own case only: add row-level security on case_id*) | svc_staff |
| `d4_policy` (D4) | **ci_pipeline only** (C-19) | svc_retrieval |
| `d9_partner` (D9) | svc_intake | svc_retrieval |
| `d41_bookings` (D4.1) | svc_booking | svc_mcp (*the default privileges also give it write access; `services/booking/sql/003_k3_in_process.sql` revokes that, and `005_ops_inbox.sql` gives it no access to the ops-inbox tables*) |
| `d42_ledger` (D4.2) | svc_booking | |
| `d5_queue` (D5) | svc_gateway, svc_staff (*the decisions table must `REVOKE INSERT, UPDATE, DELETE ... FROM svc_gateway`*, C-8, C-35) | |
| `d6_audit` (D6) | svc_gateway **insert only** | svc_staff, svc_alerts |
| `webapp_state` | svc_webapp | |
| `alerts_state` | svc_alerts | |

`d6_audit.events` is created by the init script with the K6 `AuditEvent` columns. A trigger refuses `UPDATE`, `DELETE` and `TRUNCATE` for every role, including the superuser (C-33). Verified on 7 Dec 2026 against the running database: the gateway's insert succeeds, its update and delete are refused, the superuser's delete, update and truncate are refused, and every other role is refused at the schema.

The parser sandbox, notifier and ops-feed simulator have **no** role (C-29).

## Parser sandbox (C-29, RG-17, RG-19)

`parser-sandbox` runs with `network_mode: none`, a read-only root filesystem, no capabilities, `no-new-privileges`, 1.5 GB memory, one CPU, 64 processes, no secret and no database role. Per job, the worker also sets address-space, CPU-time and output-size limits on the parser process.

Intake and the sandbox exchange files through two volumes (protocol in K8's docstring):

1. intake writes `<job>.bin`, then `<job>.req.json` (`{"kind": "pdf", "max_pages": 3}`) into `/inbox` (read-only for the sandbox);
2. the sandbox runs `python -m intake.parser.cli` unchanged and writes `<job>.json` (the `ParseResult`) or `<job>.failed` into `/outbox`;
3. intake reads the result and deletes the job's files.

`<job>` must match `contracts.runtime.SANDBOX_JOB_ID`. The image sets `NILEAIR_IN_SANDBOX=1`, so `tests/verification/test_T29_parser_sandbox.py` runs (instead of skipping) inside it; CI does exactly that.

## Reverse proxy (RQ-24, RQ-28)

nginx sets `X-Forwarded-For` to the address it saw (it never appends a client-supplied value), and uvicorn in svc-webapp trusts that header only from the proxy's fixed address (`--forwarded-allow-ips 172.30.0.10`). Bodies over 16 KB stop at the proxy, except `POST /receipts` (2 MB, RG-01). A per-IP limit of 10 requests a second (burst 20) is the per-source cap for calls with no valid token that the gateway cannot apply itself. svc-webapp runs with `--workers 1` while its limit stores are in process memory.

## Networks

| Network | Members | Internet |
|---|---|---|
| `edge` | proxy, svc-webapp | yes |
| `egress` | svc-intake | yes (extractor API) |
| `backend` | the services | no |
| `mcp` | **svc-gateway and svc-mcp only** (C-16); svc-mcp is declared but not started | no |
| `data` | Postgres and services with a role | no |
| `mail` | Mailpit, svc-webapp, svc-notify, svc-alerts | no |
| `ops_edge` | ops-proxy only (its two 127.0.0.1 ports) | yes |
| `partner` | proxy, svc-intake: nginx's one route, `/v1/partner-uploads` (RG-34). Intake is not on `edge`, the network that carries the public port. | no |
| `staff_ui` | ops-proxy, svc-staff | no |
| `mail_ui` | ops-proxy, Mailpit | no |

## Service entrypoints (owners: please add)

The `app` profile starts each service as `uvicorn <package>.main:app` (one worker), or `python -m <package>.main` for workers without HTTP. Each owner adds a small `main.py` that builds the real objects from K8 (`read_secret`, `database_conninfo`, the env names) and exposes `app`. Until a service has one, start only the platform profile.

`svc-mcp` has no `main.py` yet. Compose declares it with its networks and secrets but starts no copy (`replicas: 0`). `svc-gateway` runs the flight server in its own process instead, behind the same identity check and pinned manifest (C-16).

Requests are tracked in [`docs/process/requests-for-other-owners-rinal.md`](../docs/process/requests-for-other-owners-rinal.md).

## Images

All images are pinned by digest and were chosen under the same 7-day cooldown as Python packages: `python:3.12.16-slim` (Debian trixie), `pgvector/pgvector:0.8.7-pg16-trixie`, `axllent/mailpit:v1.34.0`, `nginxinc/nginx-unprivileged:1.30.6-alpine`. CI lists them in `images.cdx.json` and scans the built sandbox image with Trivy. To bump one: change the digest in a PR; CI's pin check, Trivy scan and the reviewer do the rest.
