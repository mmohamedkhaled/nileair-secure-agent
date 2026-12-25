# Final Security Report: NileAir Disruption Agent (Milestone 2)

Team Mayday Mitigators. Limit: 30 pages excluding appendices (brief, section 5.6).

> **Status: skeleton.** Each section below lists what the brief requires, the file that
> already holds the material, and what is still missing. Replace each "Source" line with
> the written section; keep the sources as appendices. Nothing here is final text.

## Front matter

- Team, roles and one-paragraph system summary (from `README.md` and `../milestone-2/system-card.md`).
- Counts agree everywhere (checked 9 Dec): **39 threats** (T-1 to T-39), controls C-1 to C-38,
  trust boundaries TB-1 to TB-20.
- Test count: more than 1,200 tests collected locally; quote the number from the final CI run.

## 1. Threat-model revision

- **Required:** what changed since M1 and why: new threats, re-rated threats, redesigned
  controls; revised DFDs; material from Weeks 11-15 (coding-agent and CI threats,
  deployment and runtime threats, isolation patterns).
- **Source:** `../milestone-2/threat-model-revision.md` (gateway and MCP slice),
  `../milestone-2/controls-and-verification-mansour.md` (booking, notifier, dashboard, ops feed),
  `../milestone-2/design-intake-retrieval-seed.md`, `../milestone-2/dfd/L2_Process4_Gateway_rev.drawio`, M1 DFDs in
  `docs/milestone-1/dfd/`.
- **Missing:** one merged revision table (threat, M1 rating, M2 rating, reason); revised
  DFDs for the other processes (only L2 Process 4 is revised); T-38 and T-39 added to the
  matrix; Week 11-15 threats (T-20 to T-25, T-29) shown in the DFD for build and deploy.

## 2. Control implementation (every control on a Critical or High threat)

- **Required:** for each: how, where (file, module, configuration), deviations from M1.
- **Source:** matrix sheet "Traceability Matrix", columns "implementation" and
  "deviation"; `traceability-reconciliation.md`; `../milestone-2/design-decisions.md`.
- **Done 9 Dec:** every matrix row is filled and the C-13 wording is updated. **Missing:** generate
  this section from the matrix columns O (implementation) and the deviation notes; re-run the
  suite on the Postgres stores before replacing "in-process stores" in the results.

## 3. Verification evidence

- **Required:** results of the control verification tests, the canary inputs, the observed behaviour.
- **Source:** `tests/verification/` (one file per threat, README inside), `tests/attacks/`,
  `tests/boundaries/`, `../milestone-2/trust-boundary-tests.md`, `../milestone-2/real-model-attack-testing.md`,
  `../milestone-2/live-scenario-testing.md`, JUnit XML from CI, `../milestone-2/real-model-attacks/`.
  Full stack, 10 Dec: `infra/e2e/attacks.py` (20 of 20 attacks held through real Postgres and
  embedding retrieval) and `infra/e2e/check.py` (12 of 12); see `../milestone-2/real-model-attack-testing.md`.
- **Missing:** a table threat -> test file -> canary -> expected vs observed -> run
  (CI run ID). Replace "Pass on fakes" results with the real-service run where one exists.


## 4. Supply-chain remediation

- **Required:** Part B and Part C: SBOM, scan results, summary of the remediation log, advisory-drill note.
- **Source:** `../milestone-2/supply-chain-remediation-log.md`, CI SBOM (CycloneDX) and AI-BOM artifacts,
  `../milestone-2/pipeline-security.md`, matrix sheet "Supply-Chain Inventory".
- **Missing:** the advisory-drill record is a playbook only. Write the two-page
  exposure-and-remediation note (answered from the SBOM) once the advisory is issued;
  if it has not been issued, say so in the report.

## 5. Development pipeline security

- **Required:** CI gates; AI-assisted development policy: tools, read/write/execute scope,
  rule and config files and how they were reviewed, review gate for AI-authored changes.
- **Source:** `../milestone-2/pipeline-security.md`, `.github/workflows/`, `.github/pull_request_template.md`,
  `.github/CODEOWNERS`, `infra/github/protect-main.sh`, `../milestone-2/model-settings.md`.
- **Missing:** confirm the AI-assisted policy names each tool's scope and the review gate.

## 6. Runtime monitoring and incident response

- **Required:** what is logged (every tool call at least), alert triggers, how the agent is
  stopped, one-page incident runbook.
- **Source:** `../milestone-2/runbook-monitoring-and-incidents.md`, `../milestone-2/audit-trail-design.md`, `services/alerts/`.
- **Missing:** check the runbook fits one page; state alert thresholds in one table.

## 7. Governance artifacts

- **Required:** system card (Appendix B template), audit-trail design, responsible-disclosure statement.
- **Source:** `../milestone-2/system-card.md`, `../milestone-2/audit-trail-design.md`, `../milestone-2/disclosure-statement.md`.
- **Done 9 Dec:** the system card follows Appendix B's ten sections and the name is "Omar Khalil" everywhere. **Missing:** check it stays within four pages.

## 8. Residual risk

- **Required:** accepted and open risks, plainly, each with its business consequence.
- **Source:** `../milestone-2/residual-risk.md`.
- **Done 9 Dec:** evidence column refreshed; staff login backoff and any-staff ops confirmation added
  as residual risks. **Missing:** accept or fix the two staff items.

## 9. Lessons learned and contribution log

- **Source:** `../milestone-2/contribution-log.md`. **Missing:** each member checks their own entry and commit count.

## Appendices

A. Traceability matrix (`../milestone-2/NileAir_Traceability_Matrix_M2.xlsx`). B. System card.
C. SBOM and AI-BOM. D. Supply-chain remediation log. E. Runbook. F. Revised DFDs.

## Before submitting

- [x] Matrix: no blank rows; T-38 and T-39 added; C-26 used (T-22 row).
- [x] Counts identical in README, system card, trust-boundary tests, demo script (9 Dec). [x] Slides checked (10 Dec).
- [x] `docs/milestone-2/README.md` lists the real deliverables; README status updated (10 Dec).
- [ ] Page count of sections 1-9 is 30 or fewer.
- [x] Slides and demo script updated (10 Dec): 10 minutes plus 5 of Q&A; three controls on canary inputs (approval gate, rate sheet, receipt isolation).
