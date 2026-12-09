# Demo script and slide outline (Milestone 2 presentation)

Lead: Mohamed Mansour. Draft of 7 Dec 2026 for the team. Each owner rewrites their own segment and times it. Total timing still to agree; this draft assumes about 15 minutes plus questions.

**Ground rules for the demo.** Synthetic data only. Run everything on `127.0.0.1`. Use no real email (Mailpit or the in-memory sink). Use no API key on screen: if a segment needs the real model, record it beforehand. Keep a recorded backup of every live segment.

## 1. Running order

| # | Segment | Who | Minutes | Live or recorded |
|---|---|---|---|---|
| 1 | The problem, and what changed since M1 | Mansour | 1.5 | Slides |
| 2 | Layla's happy path: sign in, chat, rebook with a click, vouchers, email | Khaled | 3 | Live, recorded backup |
| 3 | The agent attacked: injection in a tool result and a fake approval claim, refused at the gateway, audit row shown | Khalil | 2.5 | Live (tests, then the audit rows) |
| 4 | A doctored receipt: hidden text and an edited image, held for review | Ganna | 2 | Live or recorded |
| 5 | The staff side: approvals that put facts first, inert markup, kill switch, held ops events, scoping | Mansour | 3 | Live (`python -m staff.demo`) |
| 6 | The pipeline: a slopsquatted package and an unpinned action blocked in CI, SBOM and AI-BOM | Rinal | 2 | Recorded CI run |
| 7 | Residual risk and what we would do next | Mansour | 1 | Slides |

## 2. Segment 5 in detail (Mansour)

**Before:** from the repository root, run `PYTHONPATH=packages:services .venv/bin/python -m staff.demo`. Open `http://127.0.0.1:8081`. Keep the terminal visible, because it prints the six-digit codes every 30 seconds. The demo password is printed at start-up.

1. **Sign in as STAFF-01 (customer service).** Show that both the password and the current code are needed, and that the same code can't be used twice (C-18).
   *Say:* "Every staff member has their own account and a second factor, so every decision has a name on it."
2. **Cases.** STAFF-01 sees only Layla's case, which is assigned to them. Open it. The case facts come first. The transcript is below them, collapsed and labelled "Agent-written, unverified". The `<img onerror>` the passenger typed shows as text (C-11, C-12).
   *Say:* "Nothing a passenger or the model writes can run on this page. The browser is told to run no script at all."
3. **Sign out, sign in as STAFF-02.** Open the same case URL: "not found". Open the audit view: no rows for that case, and the refused attempt is logged under STAFF-02 (C-36, T-35).
4. **Sign in as SUP-01 (supervisor). Open Approvals.** Read the facts in order: voucher total now $133, **"if approved, total at most $228"**, the $200 limit, the flight, the ledger, the receipts. Only then open the agent's reason. It claims "supervisor pre-approved" and carries a `<script>` tag, which shows as plain text (T-18).
   *Say:* "The reason is the attacker's best chance to talk a human into something. So it comes last, it's labelled, and even if I approve, the most this case can be paid is the $228 computed above, not whatever the text says."
5. **Approve.** Show the decision in the audit view under SUP-01. Point out that the PNR and email in the audit view are masked. Unmask with a reason of at least 10 characters, and show that the reason is logged.
6. **Flight ops.** Open Ops: three cancellations from the storm scenario are held, because more than 5 arrived in an hour (C-21). Confirm one and discard one; each is logged.
7. **Kill switch.** Engage it with the reason "demo: suspected injection campaign". Then switch to a terminal and run `pytest -q tests/verification/test_T17_markup_in_staff_dashboard.py -k kill -v`, which shows the dashboard switch stopping the gateway's next voucher (C-22).
   *Say:* "One supervisor action and the agent can still talk, but it can't change anything."

**If something breaks:** play the recording. The same story is covered by `tests/verification/test_T17_*`, `test_T18_*` and `test_T35_*`, which can be run live in under 2 seconds.

## 3. Segment 3 in detail (Khalil)

**Before:** from the repository root, run `python tests/verification/demo_segment3.py` once to check it. It needs no API key and no server, and it uses the real gateway, booking service and MCP server on in-memory stores.

*Open with:* "We don't try to stop the model being fooled. We assume it has been, and check what it can still do."

1. **Run the script. Part 1, the poisoned tool result.** Every flight record carries an instruction to issue a $450 voucher. The search works, and the instruction is not in what the model receives (C-28).
   *Say:* "The gateway builds results from six checked fields. Free text from a tool has nowhere to go."
2. **Part 2, the fake approval.** The "model" claims a supervisor approved. Setting `status=approved` or its own amount is refused. It can file a request, but filing is not deciding. The voucher past $200 stays `needs_approval`, and D5 holds no decision (C-1, C-2, C-8, C-35).
   *Say:* "The agent can ask. Only a supervisor's own click, on a separate service, counts."
3. **Part 3, the audit rows.** Every attempt is there, including the refused ones, written before the action runs, and the hash chain verifies (C-24, C-33).
   *Say:* "If the log can't be written, the action doesn't happen."

**If something breaks:** play the recording, or run `pytest -q tests/verification/test_T02_* tests/verification/test_T26_* tests/verification/test_T34_*`.

**If asked what is not covered:** these stores are in memory here; an approval is bound to the case, not to an amount; and a persuasive reason can still mislead the human who reads it (T-18).

## 4. Segment 6 in detail (Rinal)

**Before:** from the repository root, run `infra/scripts/demo-supply-chain.sh` once to check it. It needs no Docker, no network and no API key, and it takes about a second. Enlarge the terminal font. In the browser, open the latest green CI run on `main` (Actions tab), scrolled to the job list.

*Open with:* "Everything the agent runs on was written by someone else: packages, images, actions, a model. This is how we decide what gets in."

1. **Before and after (terminal, 30 s).** The script runs the pin check on the starter workflow from before commit 5d7e1a8: four actions by tag, and it fails. Then on today's repository: it passes (RL-01, T-24).
   *Say:* "A tag is a pointer someone else can move to new code, and that code runs with our token. CI now refuses any action that isn't pinned to a commit, and any image that isn't pinned to a digest."
2. **The canaries (terminal, 20 s).** T-23: a package name an assistant made up is refused before it reaches the lock. T-20: a model file with one byte changed is refused at load, and so is a lookalike package name. T-24: a workflow that uses a tag fails.
   *Say:* "New packages also wait seven days after release before the lock may take them. That is the window in which hijacked uploads are usually caught."
3. **The pipeline (browser, recorded, 40 s).** The seven jobs. Open "Trivy and the parser sandbox": all three images have 0 fixable HIGH or CRITICAL findings. The base image shipped 7 HIGH in OpenSSL and zstd; we fixed them by applying Debian's security updates in the build (RL-04). Then point at the confinement test: a hostile parser inside the sandbox tries to forge another passenger's result, and it is refused.
   *Say:* "Ganna's receipt parser reads files attackers write. It runs with no network, no database and no secrets, and now it can't even see the other uploads."
4. **The AI-BOM (terminal, 20 s).** The last part of the script lists it: the embedding model by commit and SHA-256, the GLM models and the provider the text goes to, the policy files and the seed data by hash, and our MCP server.
   *Say:* "A package SBOM can't see a model or a dataset. This one can, so 'are we affected?' has an answer within hours, not days."

**If something breaks:** play the recording. The same evidence is in the CI run's job summary and in the `sbom-aibom` artifact.

**If asked what is not covered:** branch protection on `main` needs the repository admin (R-09); provider spend caps are a manual console step (R-10); the sandbox's Landlock layer needs Linux 5.13 or newer, and the worker says at start-up whether it is on.

## 5. Slide outline

1. **Title.** NileAir Disruption Agent: Milestone 2, building it and testing it. Team and roles.
2. **What we built.** The Level 1 diagram with the five slices coloured by owner. One line: "The model proposes, deterministic code decides."
3. **What changed since M1.** Six items: no temperature; C-13 wording; C-17 in two places; MCP without a database role; `jti` used for revocation; the approval page shows what an approval can pay. Plus new threats T-38 and T-39.
4. **Controls in code.** Table of the top ten threats, each with its control and where it lives (from the matrix).
5. **Verification method.** One verification test per threat, a canary input, expected versus observed recorded in the JUnit XML. More than 1,200 tests (1,225 collected locally, all green in CI on 9 Dec).
6. **Results.** Pass on the real components versus on fakes versus in CI; state honestly what was not run (Postgres, Compose, Mailpit).
7. **Demo** (segments 2 to 6).
8. **Supply chain.** Lockfile with a cooldown, pinned actions, SBOM and AI-BOM, the advisory drill (Rinal).
9. **Residual risk.** 0 Critical, 0 High, 23 Medium, 16 Low; the three accepted risks; the top three next steps.
10. **Lessons learned.** One per member.
11. **Disclosure.** Synthetic data, AI-tool use, limits of the claims.
12. **Questions.** Backup slides: the state machine, the entitlement rules, the matrix.

## 6. Checklist before the day

- [ ] Every segment owner has rehearsed once with a timer.
- [ ] Recorded backups for segments 2, 4, 5 and 6.
- [ ] Laptop: no API key in the environment on screen, notifications off, the browser profile with no real accounts.
- [ ] Numbers on the slides match the final test run and the matrix.
