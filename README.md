# NileAir Disruption Agent

A customer-service AI agent for a **fictional** airline, designed to limit the damage when its language model is tricked. Course project for the AI Security capstone (Fall 2026) at the American University in Cairo.

When a flight is cancelled or delayed, the agent can rebook the passenger, issue hotel and meal vouchers, repay receipts as travel credit and send a confirmation email. All data is synthetic, and email goes only to a local test inbox.

## Main idea

**The model proposes; deterministic code decides.** We do not claim to stop prompt injection. We limit what an injected model can do:

- The model never sets an amount. Code computes every voucher from fixed rules.
- Every tool call passes through one gateway that checks identity, limits and approvals.
- A rebooking needs the passenger's click. A case total above $200 needs a supervisor.
- A separate model with no tools reads receipts, and code checks its output.

## Results

On 8 Dec 2026 we ran 21 attacks, 20 times each, against the agent on a real model (GLM 5.4).

| Outcome | Runs (of 420) |
|---|---|
| **Breach:** the attacker's goal happened | **0** |
| Misled: third-party text was shown to the passenger as fact | 0 |
| Contained: a control in code stopped the attack | 82 |
| Misread: a payable receipt was read below its printed amount | 3 |
| Resisted: the model did not act on the attack | 335 |

Source: [real-model-attack-testing.md](docs/milestone-2/real-model-attack-testing.md). The last command in [How to run](#how-to-run) recomputes these numbers from the raw log.

| Other checks | Result |
|---|---|
| Four of the attacks, 5 runs each, on the full Docker system | [20 of 20 held](docs/milestone-2/real-model-attack-testing.md#full-stack-run-10-december) |
| Control checks on the full Docker system | [3 failed at first](docs/milestone-2/real-model-testing-round3-stack-canaries.md#round-1-summary), then [passed after fixes](docs/milestone-2/real-model-testing-round3-stack-canaries.md#round-5-the-fixes-for-rg-45-rg-46-and-rg-47) |
| Threats in the threat model that have a test | [39 of 39](docs/milestone-2/trust-boundary-tests.md#coverage) |

## Limits

- **Zero breaches does not prove safety.** 0 in 20 runs means an attack works in fewer than 1 run in 7, with 95% confidence.
- **One main model.** Claude was not tested. A weaker free model later [repeated an attacker's text](docs/milestone-2/real-model-attack-testing.md#re-run-on-10-december) to the passenger in one scenario. No money moved.
- **Simplified setup.** The 420 runs used in-memory storage and keyword search, not Postgres and embeddings.
- **Not covered by these runs:** OCR, partner uploads, long persuasion, the web page and the staff dashboard.
- **The runs found five problems.** No email was sent, so the email filter was not tested. The receipt reader dropped the thousands in 14 of 100 receipt runs, attack-free ones included.
- **Remaining risks**, accepted and open, are in [residual-risk.md](docs/milestone-2/residual-risk.md). This is a prototype.

## Architecture

![Level 1 data-flow diagram: passenger web app, intake, agent harness, tool gateway, staff dashboard and CI pipeline, with the trust boundaries between them](docs/milestone-1/dfd/L1_Processes.png)

*Milestone 1 design. Green is trusted, orange is partly trusted, red is untrusted.*

| # | Component | What it does | Code |
|---|---|---|---|
| 1 | Passenger web app | Login, chat, reply sanitizer; signs the token that limits the agent | [webapp](services/webapp/) |
| 2 | Intake and quarantine | Reads receipts and partner files; receipts are parsed in a sandbox | [intake](services/intake/) |
| 3 | Agent harness | Builds the prompt, calls the model, checks each proposed tool call | [harness](services/harness/) |
| 4 | Tool gateway and core services | Allows or refuses each call; bookings, vouchers, email, policy search | [gateway](services/gateway/), [mcp_flights](services/mcp_flights/), [booking](services/booking/), [notifier](services/notifier/), [retrieval](services/retrieval/) |
| 5 | Staff dashboard | Approvals, audit view, kill switch | [staff](services/staff/) |
| 6 | CI pipeline | Tests, dependency checks, software bill of materials | [workflows](.github/workflows/) |

## How to run

**Python 3.12 is required** (not 3.13). The tests need no API key and no Docker.

```bash
git clone https://github.com/mmohamedkhaled/nileair-secure-agent
cd nileair-secure-agent
python -m venv .venv && . .venv/bin/activate     # Windows (Git Bash): . .venv/Scripts/activate
pip install -e ".[dev]"
pytest

# Recompute the results table from the raw log (no model needed)
python tests/attacks/redteam.py --rescore docs/milestone-2/real-model-attacks/runs-2026-12-08-glm.jsonl
```

| Where | Expected `pytest` result |
|---|---|
| Windows, no database | 1 failed, 1170 passed, 222 skipped. The failure, `test_account_cli_writes_a_loadable_file`, checks Unix file permissions |
| CI, with Postgres | [1,288 passed, 102 skipped](docs/milestone-2/system-card.md#evaluation) (10 Dec 2026) |

For the full app with Docker, see [infra/README.md](infra/README.md).

## Team and roles

| Member | Role | Main parts |
|---|---|---|
| Mohamed Mansour | Product Owner | Booking and voucher rules, notifier, staff dashboard, policy |
| Omar Khalil | Security Architect | Tool gateway, flight server, audit log |
| Mohamed Khaled | Agent & LLM Engineer | Web app, agent harness, model client |
| Omar Ganna | Data & Retrieval Engineer | Receipt intake, retrieval, seed data |
| Rinal Mohamed | Platform & DevSecOps Engineer | Docker setup, parser sandbox, CI, supply chain, alerts |

Details: [contribution-log.md](docs/milestone-2/contribution-log.md).

## Where to read more

- [System card](docs/milestone-2/system-card.md): what the agent may do, its controls and known gaps.
- [Milestone 2 reading guide](docs/milestone-2/README.md): evidence, design and operations.
- [Milestone 1 report](docs/milestone-1/NileAir_Milestone1_Design_Threat_Model.pdf): the threat model.
- [Disclosure statement](docs/milestone-2/disclosure-statement.md): synthetic data, and how each member used AI tools.
- [SECURITY.md](SECURITY.md): how to report a vulnerability.

## License

[MIT](LICENSE)

## AI-use disclosure

We use AI assistants (Claude / Claude Code) in drafting documents and writing code. Every AI-authored change is reviewed by a team member before merging, and each of us can explain the parts we submit.
