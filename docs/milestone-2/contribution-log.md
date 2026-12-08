# Contribution log and lessons learned (report section 9)

Compiled by Mohamed Mansour on 7 Dec 2026 from the work plan and `git log --all`. Each member corrects their own row and writes their own lessons. Commit counts include unmerged branches and will change before submission.

## 1. Who did what

| Member | Role | Main contributions (M2) | Branches | Commits (7 Dec) |
|---|---|---|---|---|
| Mohamed Mansour | Product Owner | K3 confirmed; booking and voucher service with the entitlement engine (C-2, C-3, C-17); notifier (C-10); staff dashboard (C-11, C-12, C-18, C-22 button, C-24 staff rows, C-36); flight-ops simulator and signed-event inbox (C-21); policy corpus; tests T-12, T-16, T-17, T-18, T-35; system card; report sections 7 to 9; demo script and slides lead; final PDF | `mansour/core-dashboard-notifier` | Not yet committed |
| Mohamed Khaled | Agent & LLM | Web app and sign-in (C-13, C-37), harness and memory, LLM client and model settings, link and PII handling (C-9, C-15); tests T-1, T-8, T-13, T-14, T-32, T-36; design decisions log | main | 41 |
| Mohamed Khalil | Security Architect | Tool gateway (C-1, C-8, C-31, C-35), MCP flight server (C-16), D5 store, hash-chained audit log (C-24, C-33); tests T-2, T-6, T-9, T-11, T-26, T-31, T-34; threat-model revision, audit-trail design, matrix reconciliation; review of Khaled's requests and of teammates' pull requests; meal-voucher fix | `khalil/*` | 11 |
| Ganna | Data & Retrieval | K5 and K7 extensions and seed fixtures; receipt intake with the parser sandbox, extractor and validator (C-4, C-5, C-6, C-34); retrieval with the C-7 merge; partner uploads; staff receipt review; tests T-3, T-4, T-5, T-22, T-27, T-28, T-29 | `ganna/*` | 32 |
| Rinal | Platform & DevSecOps | Compose, database roles, secrets (K8), parser sandbox container; CI gates, pinning, SBOM and AI-BOM (C-19, C-20, C-27, C-38); alerts and audit-head export (C-25, C-33); tests T-20, T-23, T-24 (and changes to T-13, T-14, T-36); remediation log, runbook | `rinal/*` | 20 |

## 2. How we worked

- One branch per task, merged by pull request with two reviewers (C-19). AI-assisted pull requests are labelled `ai-assisted`.
- Interfaces first: the contracts K1 to K8 in `packages/contracts` were agreed before the code, with fakes, so every slice could be built and tested before its neighbours existed.
- Requests between owners go in a `requests-for-other-owners-*.md` file with an ID and status, so nothing depends on a chat message.

## 3. Lessons learned (Mansour)

1. **Make the deterministic part own the decision, and test that it does.** A rule checked in two places (for example the rebook click in the gateway and in K3, or flagged facts in the store and in the engine) cost little and meant each test could attack one layer as if the other had failed.
2. **Put the numbers in one place and test the prose against them.** The policy corpus quotes `rules.py`, and a test fails if they drift. Without this, the policy the agent reads and the amount the engine pays would disagree sooner or later. That is T-19 in a quieter form.
3. **"Approval" needs an object.** M1 said "supervisor approval over $200" without saying approval *of what*. In code, the approval turned out to be per case, not per amount. Showing the supervisor the computed "at most" figure was a cheap partial fix. The real fix belongs in the design, not the UI.
4. **The state machine should have been in M1.** The gateway's step gate and K3's states were built separately, and they disagreed in one place (rebooking after vouchers). Writing the transitions into the contract earlier would have caught it.
5. **Logging reads, not only writes, changes the design.** C-36 needs every staff read logged *before* the page is shown, so the dashboard needs write access to the audit table. That broke an assumption in the database roles.
6. **Test canaries can flake.** A random hex canary sometimes looked like a phone number and was redacted. Canaries need to come from an alphabet the filters can never touch.
7. **In-process first was the right order, but it is not evidence of deployment.** The in-process build let five people integrate early. Our matrix should keep "real service" and "real deployment" apart until Postgres and Compose runs exist.

## 4. Lessons learned (other members)

*Each member adds three to five points here.*

- Mohamed Khaled:
- Mohamed Khalil:
  1. **Assume the model is already fooled.** The gateway's tests send the calls an injected model would send. That made each control something we could attack and record, instead of a hope about prompts.
  2. **Passing on fakes is not passing.** The meal-voucher fault passed every test of the engine and the gateway. It showed only when the same call was repeated through the real booking service. Test repetition and sequences, not only single requests.
  3. **An allow-list beats a filter.** Building tool results from a few checked fields stopped injected text completely. The email note filter, which has to guess what is dangerous, still let some numbers and links through.
  4. **A review comment is not a control.** A pull request with changes requested was still merged. Branch protection should have blocked it.
  5. **Say what an approval approves.** Our approval is bound to the case, not to an amount. M1 should have defined the approval object before we built around it.
- Ganna:
- Rinal:
