# NileAir Disruption Agent

A secure agentic application built for the AI Security capstone (Fall 2026) at the American University in Cairo.

NileAir is a **fictional** Cairo-based airline. When a flight is cancelled or delayed, its disruption agent handles the passenger's case end to end. It rebooks the passenger, issues partner-hotel and meal vouchers, reimburses receipted expenses as travel credit within policy, and sends a confirmation email.

The design principle is **the model proposes; deterministic code disposes.** Every side effect passes through a single tool gateway that enforces identity, limits and approvals in code. The design does not claim to stop prompt injection. It limits what an injected model can do.

> **All data in this project is synthetic.** NileAir, its passengers, flights, partners and policies are invented. No email, payment or third-party write leaves the local sandbox (email goes to a local Mailpit sink).

## Status

| Milestone | Scope | Status |
|---|---|---|
| 1. Design & Threat Model | DFDs (L0–L2), 20 trust-boundary IDs, 39 STRIDE threats (37 in M1, 2 added in M2), risk assessment, defense design, permission model, supply-chain inventory | Submitted. See [`docs/milestone-1/`](docs/milestone-1/) |
| 2. Finished Product | Working application, control verification tests, CI security gates, SBOM/AI-BOM, system card | Report and slides in `docs/milestone-2/` (presentation 10 Dec 2026); start at [`docs/milestone-2/final-security-report.md`](docs/milestone-2/final-security-report.md) |

## Architecture at a glance

| # | Component | Role |
|---|---|---|
| 1 | Passenger web app | Login (PNR plus one-time code), chat, reply sanitizer; issues the signed capability token |
| 2 | Intake and quarantine | Receipt and partner uploads, sandboxed parser, hidden-text check, tool-less extractor LLM, validator (dual-LLM pattern) |
| 3 | Agent harness | Context assembler, model caller with loop limits, tool-call parser (planner-executor loop) |
| 4 | Tool gateway and core services | Token and case-state checks, step-gated tool allow-list, entitlement engine, approval routing, audit writer; MCP flight-inventory server; booking and voucher service; templated notifier; retrieval |
| 5 | Staff dashboard | Handoffs, supervisor approvals, audit view, kill switch |
| 6 | CI pipeline | Review, security gates, SBOM, policy ingest, deploy |

See the [Level 1 DFD](docs/milestone-1/dfd/L1_Processes.png) and the [agent-loop Level 2 DFD](docs/milestone-1/dfd/L2_Process3_Agent_Loop.png).

## Repository layout

```
packages/contracts/     Interface contracts K1-K8 (Pydantic) and in-memory fakes
services/               One folder per component (web app, harness, gateway, MCP, ...)
seed/                   Synthetic seed data and fixtures
policy/                 Policy corpus (Markdown)
infra/                  Compose, DB roles, secrets layout, sandbox
tests/                  Contract tests; verification/ holds one test file per threat ID
docs/
  milestone-1/          Design & Threat Model report, slides, traceability matrix
    dfd/                Data-flow diagrams (.drawio sources + rendered .png)
    draft/              Early report draft (kept for history)
  milestone-2/          Final report, matrix, SBOM/AI-BOM, system card
```

## Development

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
ruff check . && pytest                           # no API key needed; tests use FakeLLM
python -m contracts.token keygen                 # local token keys into ./secrets (gitignored)
```

Copy `.env.example` to `.env` for local runs. Tests that call the real model are marked `live` and run only with `pytest --live`.

## Security

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Team: Mayday Mitigators

| Role | Member |
|---|---|
| Product Owner | Mohamed Mansour |
| Security Architect | Omar Khalil |
| Agent & LLM Engineer | Mohamed Khaled |
| Data & Retrieval Engineer | Omar Ganna |
| Platform & DevSecOps Engineer | Rinal Mohamed |

## License

[MIT](LICENSE).

## AI-use disclosure

We use AI assistants (Claude / Claude Code) in drafting documents and writing code. Every AI-authored change is reviewed by a team member before merging, and each of us can explain the parts we submit.
