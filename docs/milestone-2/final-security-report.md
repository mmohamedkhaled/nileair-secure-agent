# Final Security Report: NileAir Disruption Agent (Milestone 2)

Team Mayday Mitigators. Limit: 30 pages excluding appendices (brief, section 5.6).

> **Status: skeleton.** Each section below lists what the brief requires, the file that
> already holds the material, and what is still missing. Replace each "Source" line with
> the written section; keep the sources as appendices. Nothing here is final text.

## Front matter

- Team, roles and one-paragraph system summary (from `README.md` and `system-card.md`).
- Counts must agree everywhere: **39 threats** (T-1 to T-39), controls C-1 to C-38,
  trust boundaries TB-1 to TB-20. Fix the older "37 threats" wording before submitting.
- Test count: take the number from the final CI run, not from older documents (they say 658; the tree has about 900).

## 1. Threat-model revision

- **Required:** what changed since M1 and why: new threats, re-rated threats, redesigned
  controls; revised DFDs; material from Weeks 11-15 (coding-agent and CI threats,
  deployment and runtime threats, isolation patterns).
- **Source:** `threat-model-revision.md` (gateway and MCP slice),
  `controls-and-verification-mansour.md` (booking, notifier, dashboard, ops feed),
  `design-intake-retrieval-seed.md`, `dfd/L2_Process4_Gateway_rev.drawio`, M1 DFDs in
  `docs/milestone-1/dfd/`.
- **Missing:** one merged revision table (threat, M1 rating, M2 rating, reason); revised
  DFDs for the other processes (only L2 Process 4 is revised); T-38 and T-39 added to the
  matrix; Week 11-15 threats (T-20 to T-25, T-29) shown in the DFD for build and deploy.

## 2. Control implementation (every control on a Critical or High threat)

- **Required:** for each: how, where (file, module, configuration), deviations from M1.
- **Source:** matrix sheet "Traceability Matrix", columns "implementation" and
  "deviation"; `traceability-reconciliation.md`; `design-decisions.md`.
- **Missing:** matrix rows for T-1, T-3, T-8, T-13, T-22, T-28, T-32, T-36 are blank, and
  T-4, T-5, T-26, T-27 are partly blank. Fill them first: this section is generated from them.
  Update the C-13 wording (3 per device, 10 per code).

## 3. Verification evidence

- **Required:** results of the control verification tests, the canary inputs, the observed behaviour.
- **Source:** `tests/verification/` (one file per threat, README inside), `tests/attacks/`,
  `tests/boundaries/`, `trust-boundary-tests.md`, `real-model-attack-testing.md`,
  `live-scenario-testing.md`, JUnit XML from CI, `real-model-attacks/`.
- **Missing:** a table threat -> test file -> canary -> expected vs observed -> run
  (CI run ID). Replace "Pass on fakes" results with the real-service run where one exists.
  Fix "all 37 threats" in `trust-boundary-tests.md`.

## 4. Supply-chain remediation

- **Required:** Part B and Part C: SBOM, scan results, summary of the remediation log, advisory-drill note.
- **Source:** `supply-chain-remediation-log.md`, CI SBOM (CycloneDX) and AI-BOM artifacts,
  `pipeline-security.md`, matrix sheet "Supply-Chain Inventory".
- **Missing:** the advisory-drill record is a playbook only. Write the two-page
  exposure-and-remediation note (answered from the SBOM) once the advisory is issued;
  if it has not been issued, say so in the report.

## 5. Development pipeline security

- **Required:** CI gates; AI-assisted development policy: tools, read/write/execute scope,
  rule and config files and how they were reviewed, review gate for AI-authored changes.
- **Source:** `pipeline-security.md`, `.github/workflows/`, `.github/pull_request_template.md`,
  `.github/CODEOWNERS`, `infra/github/protect-main.sh`, `model-settings.md`.
- **Missing:** confirm the AI-assisted policy names each tool's scope and the review gate.

## 6. Runtime monitoring and incident response

- **Required:** what is logged (every tool call at least), alert triggers, how the agent is
  stopped, one-page incident runbook.
- **Source:** `runbook-monitoring-and-incidents.md`, `audit-trail-design.md`, `services/alerts/`.
- **Missing:** check the runbook fits one page; state alert thresholds in one table.

## 7. Governance artifacts

- **Required:** system card (Appendix B template), audit-trail design, responsible-disclosure statement.
- **Source:** `system-card.md`, `audit-trail-design.md`, `disclosure-statement.md`.
- **Missing:** system card must follow Appendix B's ten sections (add the monitoring and
  incident-response and the reporting-issues sections); remove "658 tests" and "Postgres
  not yet evaluated". Use one spelling of the Security Architect's name across files.

## 8. Residual risk

- **Required:** accepted and open risks, plainly, each with its business consequence.
- **Source:** `residual-risk.md`.
- **Missing:** refresh to final status (it is dated 7 Dec: unmerged branches, "matrix row to
  fill"); known open items to list honestly: note-filter gaps (comma-separated phone,
  ideographic dot, asterisk separators), the policy text lacking the one-meal-voucher-a-day
  rule, login backoff against supervisor accounts, any CS staff confirming held ops events.

## 9. Lessons learned and contribution log

- **Source:** `contribution-log.md`. **Missing:** each member checks their own entry and commit count.

## Appendices

A. Traceability matrix (`NileAir_Traceability_Matrix_M2.xlsx`). B. System card.
C. SBOM and AI-BOM. D. Supply-chain remediation log. E. Runbook. F. Revised DFDs.

## Before submitting

- [ ] Matrix: no blank rows for Critical/High threats; T-38 and T-39 added; C-26 used or dropped.
- [ ] Counts (threats, tests, controls) identical in README, report, system card, slides.
- [ ] `docs/milestone-2/README.md` lists the real deliverables; README status updated.
- [ ] Page count of sections 1-9 is 30 or fewer.
- [ ] Slides and demo script updated (10 minutes plus 5 of Q&A; three controls on canary inputs).
