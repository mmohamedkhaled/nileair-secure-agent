# Disclosure statement (report section 7)

Compiled by Mohamed Mansour on 7 Dec 2026. Each member confirms or corrects their own row before the final PDF.

## 1. Data

- **Everything is synthetic.** No real passenger, booking, flight, staff member, partner hotel, payment card or receipt is used anywhere in the repository, the tests, the demo or the report. Names (for example Layla Haddad, Nour Saeed, Hossam Fathy), booking references, flight numbers (NA417, NA419) and partner IDs are invented. NileAir is a fictional airline, and any resemblance to a real airline is unintended.
- **Email** goes only to a local Mailpit. Every address is on a reserved domain (`.example`, `.test`, `.invalid`), and the notifier refuses any other host or recipient.
- **Attack inputs are harmless.** Canaries are random letter strings. Phishing notes point to reserved domains and fictional numbers. Script canaries only try to set a page title, and they never run because of the CSP. Receipt canaries are synthetic PDFs and images made for the tests.
- **No secrets in Git.** Gitleaks runs on every push. Secrets come from files mounted at run time (K8). The staff accounts in the tests use fixed, test-only TOTP secrets and one test password, all marked as such.
- **Model provider.** Only during development runs with a real API key does conversation text reach Anthropic's API. That text is synthetic. The provider's API data terms apply (M1, R7).

## 2. Use of AI tools

Team rule (work plan): AI assistance is allowed if it is disclosed, and the member who commits the work understands it and answers for it. Pull requests with AI-assisted work carry the `ai-assisted` label. *(Mansour: check this against the course's own AI policy before submission.)*

| Member | Tool | Used for | How it was checked |
|---|---|---|---|
| Mohamed Mansour | Claude Code (Anthropic, model Claude Opus 5.5), in VS Code | Most of the code, tests and first drafts of the documents in this slice, under my direction and from the team's work plan: booking and entitlement service, notifier, staff dashboard, ops-feed simulator, policy corpus, SQL, verification tests T-12, T-16, T-17, T-18 and T-35, and report sections 7 to 9 and the system card | The rules come from M1 and the work plan (policy numbers, controls, interfaces). The full suite (658 passed) and ruff were run on 7 Dec 2026. *(Mansour: confirm your own review of the code and tests here before submission; the PR reviewers are the second check.)* Every numeric rule is tested against the policy text. Decisions that changed the design are listed in [controls-and-verification-mansour.md](controls-and-verification-mansour.md) |
| Mohamed Khaled | *to fill* | | |
| Mohamed Khalil | Claude Code (Anthropic, model Claude Sonnet 5.5), in the desktop app | Most of the code, tests and first drafts of the documents in this slice, under my direction and from the team's work plan: tool gateway, audit log, D5 store, MCP flight server, verification tests T-2, T-6, T-9, T-11, T-26, T-31 and T-34, the shared audit hash, the meal-voucher fix, audit-trail design, threat-model revision, revised gateway DFD, matrix reconciliation, and drafts of my pull-request reviews | Controls and interfaces come from M1, the work plan and the contracts. Targeted tests and ruff were run on each change, and CI runs the full suite on every pull request. Findings in my reviews were reproduced by running the code where they say so. *(Khalil: add your own review of the code and tests here before submission.)* |
| Ganna | *to fill* | | |
| Rinal | *to fill* | | |

What AI tools were **not** used for: deciding risk ratings or accepting risks (the Product Owner does this with the owners); approving pull requests (two human reviewers, C-19); or producing any data presented as real.

## 3. Limits of what we claim

- The tests show the controls hold for the inputs we tried, on this build. They do not prove that no other input gets through.
- Results marked "on fakes" or "in-process stores" have not been repeated on Postgres and the Compose network. The residual-risk section lists these.
- The model's behaviour was sampled, not exhausted (Khaled's canary runs). The controls are designed so that a misbehaving model cannot change an amount, a booking without consent, or a decision.

## 4. Conflicts of interest and licences

None. Third-party components and their licences are listed in the SBOM and AI-BOM (Rinal). The embedding model `BAAI/bge-small-en-v1.5` is recorded as MIT in the AI-BOM pin. The Claude models are used under Anthropic's commercial terms.
