# Milestone 2: reading guide

This folder holds the evidence, design and operations documents for the finished system.

## Start here

1. [system-card.md](system-card.md): what the agent is, what it may do, and its known limits.
2. [real-model-attack-testing.md](real-model-attack-testing.md): 21 attacks on the real model, with results and limits.
3. [residual-risk.md](residual-risk.md): the risks that remain, accepted or open.

## Evidence

| File | What it shows |
|---|---|
| [NileAir_Traceability_Matrix_M2.xlsx](NileAir_Traceability_Matrix_M2.xlsx) | Each threat with its controls, tests and results |
| [trust-boundary-tests.md](trust-boundary-tests.md) | Tests for every trust boundary and threat |
| [controls-and-verification-mansour.md](controls-and-verification-mansour.md) | Booking, notifier, dashboard and ops-feed controls, and how they were tested |
| [real-model-attack-testing-round2.md](real-model-attack-testing-round2.md) | Round 2: new attacks and product checks, and the fixes they led to |
| [real-model-testing-round3-intake-retrieval.md](real-model-testing-round3-intake-retrieval.md) | Round 3: receipts, partner files and search on the full system |
| [real-model-testing-round3-stack-canaries.md](real-model-testing-round3-stack-canaries.md) | Round 3: the other controls on the full system, with three failures and their fixes |
| [live-scenario-testing.md](live-scenario-testing.md) | Whether passengers get the right help from the real model |
| [real-model-attacks/](real-model-attacks/) | Raw logs of the runs, and the attack documents |

## Design

| File | What it covers |
|---|---|
| [threat-model-revision.md](threat-model-revision.md) | What changed in the threat model since Milestone 1 (gateway and flight server) |
| [dfd/L2_Process4_Gateway_rev.drawio](dfd/L2_Process4_Gateway_rev.drawio) | The revised gateway diagram (open with draw.io) |
| [design-decisions.md](design-decisions.md) | Decision log for the web app, agent harness and model client |
| [design-intake-retrieval-seed.md](design-intake-retrieval-seed.md) | Receipt intake, retrieval and seed data |
| [model-settings.md](model-settings.md) | The models, their settings and what is sent to the provider |
| [audit-trail-design.md](audit-trail-design.md) | What the audit log records and how it is protected |
| [design-voucher-cancellation.md](design-voucher-cancellation.md) | A proposal only; it is not built |

## Operations

| File | What it covers |
|---|---|
| [runbook-monitoring-and-incidents.md](runbook-monitoring-and-incidents.md) | Alerts, the kill switch and what to do in an incident |
| [pipeline-security.md](pipeline-security.md) | The CI security checks and their limits |
| [supply-chain-remediation-log.md](supply-chain-remediation-log.md) | Supply-chain problems found and fixed |
| [contribution-log.md](contribution-log.md) | Who did what, and lessons learned |
| [disclosure-statement.md](disclosure-statement.md) | Synthetic data, AI use and the limits of our claims |
| [NileAir_Milestone2_Slides.pptx](NileAir_Milestone2_Slides.pptx) | The final presentation |

The team's working notes are in [docs/process/](../process/).
