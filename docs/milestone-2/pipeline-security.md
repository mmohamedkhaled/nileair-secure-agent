# Pipeline security

Report section 5. CI gates: Rinal Mohamed. AI-assisted development policy and review gate: Mohamed Khaled (section at the end).
Controls: C-19, C-20, C-27, C-38. Threats: T-19, T-20, T-23, T-24, T-25, T-29 (image half).

## Threat model for the pipeline

The build zone is trusted (M1 TB-15): what CI builds is what runs. That trust holds only if:

- each input is the thing that was reviewed: code, dependencies, base images, models, actions and tools;
- CI cannot be turned against us, whether by leaking a secret or by writing policy without review.

Each gate below closes one way that trust could break, and each one fails the build rather than warning.

## The gates

The workflow `.github/workflows/ci.yml` runs on every push to any branch, on every pull request and on demand. Its token has `contents: read` only.

| CI job (required check) | Gate | Fails when | Control | Threat | Tool and pin |
|---|---|---|---|---|---|
| lint and tests | Hash-pinned install, `ruff check`, `ruff format --check`, pytest with JUnit XML; the verification evidence (threat, canary, control, expected, observed) goes to the job summary and an artifact | Any test fails; a hash does not match | C-20 | All verification tests | pip `--require-hashes` |
| pins, lockfile, admission and OSV-Scanner | Pin check | An action not pinned to a 40-hex SHA, or an image not pinned by digest, anywhere in workflows, Dockerfiles or Compose | C-20 | T-24 | `packages/supplychain/pins.py` |
| | Lockfile in sync | `pyproject.toml`, `uv.lock` and `requirements/*.txt` disagree | C-20 | T-20 | uv 0.13.10, `infra/scripts/lock.sh --check` |
| | Admission check (pull requests) | A newly added package does not exist, or is a young lookalike of a popular name. An old lookalike gets REVIEW, and the reviewer decides | C-27 | T-23, T-20 | `packages/supplychain/admission.py` |
| | OSV-Scanner | A known vulnerability in any locked runtime, dev or CI-tool package | C-20 | T-20 | OSV-Scanner 2.7.1 |
| SBOM, AI-BOM and licence report | CycloneDX 1.6 SBOM of the exact runtime environment, AI-BOM (models, datasets, MCP server, API) and image BOM; schema validation; licence gate | A BOM is invalid; a runtime dependency is GPL or AGPL | C-20 | — | cyclonedx-bom 8.0.1, `supplychain.bom`, `supplychain.licenses` |
| gitleaks (whole history) | Secret scan of every commit, not just the diff | Any secret pattern outside the one narrow allowlist (model SHA pins) | C-38 | — | gitleaks 8.30.1 |
| Trivy and the parser sandbox (C-29) | Trivy on the repository (vulnerabilities, misconfigurations, secrets); build both images; Trivy on each image | A fixable HIGH or CRITICAL vulnerability | C-20 | T-29 (base image) | Trivy 0.76.2 |
| | Sandbox isolation probe, with the image run as Compose runs it | The sandbox can reach the network or the database, can write its root filesystem, has capabilities, or can see a secret | C-29 | T-29 | — |
| | T-29 canary inside the sandbox | A malformed PDF escapes the parser (runs once intake's test lands) | C-29 | T-29 | — |
| model checksum and ModelScan (T-20, T-25) | Fetch every pinned model through the checksum loader; ModelScan on the result; ModelScan self-test on a canary pickle | Any file hash differs from the pin; a pickle or unknown file type is present; ModelScan finds an issue or misses the canary | C-20 | T-20, T-25 | ModelScan 0.8.8, `supplychain.models` |
| policy ingest check (C-19, RG-21) | Chunk, hash and validate `policy/` (check mode until pgvector exists) | The corpus does not parse | C-19 | T-19 | retrieval's ingest command |
| two reviewers (`policy-review.yml`) | A PR touching `policy/` needs two approvals from people other than the author, on the current head commit; the job summary lists every changed amount | Fewer than two fresh approvals from non-authors | C-19 | T-19 | `infra/ci/policy_review.py` |

### How the tools themselves are trusted

A scanner that has been tampered with passes everything, so the tools are pinned like everything else:

- **gitleaks, Trivy and OSV-Scanner** are downloaded by `infra/ci/install-tool.sh` at a fixed version. The script checks each download against a SHA-256 written in the script before running it. Using the binary rather than `gitleaks-action` also removed a dependency on the GitHub API: that action had never run successfully on a PR (RL-06).
- **Python CI tools** (cyclonedx-bom, ModelScan, huggingface_hub, uv) install from `requirements/ci-tools.txt` with hashes.
- **Every action** is pinned to a commit SHA (RL-01).
- **Dependabot** (`.github/dependabot.yml`) proposes updates to actions, Python packages and Docker digests. Each proposal waits out a 7-day cooldown and then goes through the same gates and review as any other change.

### Release cooldown

`uv.lock` resolves against PyPI as it was 7 days earlier (`exclude-newer`). Hijacked or typosquatted uploads are usually found and yanked within days. The cooldown keeps them out of our lock during that window. It also kept out a breaking `opentelemetry-api` release (RL-03), and the same rule held back a 6-day-old Trivy (RL-10). An urgent security fix can move the date for one lock, recorded in the remediation log.

## Review and merge rules

- **Branch protection on `main`**. **Status: active, checked on GitHub on 25 Dec 2026.** GitHub enforces these rules through a repository ruleset named "Protect main", created on 10 Dec 2026:
  - changes need a pull request, and every check above is required;
  - one approving review;
  - new commits dismiss earlier approvals, and conversations must be resolved;
  - no force-pushes or deletions, and a linear history;
  - nobody can bypass the rules, admins included.

  Two rules in the planned script (`infra/github/protect-main.sh`) are **not** enforced: the approval does not have to come from a code owner, and the branch does not have to be up to date with `main`.
- **CODEOWNERS** (`.github/CODEOWNERS`): maps each directory to its owner, so GitHub asks the owner to review a change in their slice. The ruleset does not require that owner's approval (see above). `policy/` belongs to Mansour (text) and Khalil (Security Architect). The `two reviewers` check then requires a second approval from someone other than the author.
- **Policy index writes**: only the `ci_pipeline` database role can write the policy index (D4). Retrieval reads it, and no service can change it at runtime (`tests/infra/test_compose.py::test_only_ci_writes_the_policy_index`).
- **PR template** (`.github/pull_request_template.md`): contains the threats and controls touched, a checklist (tests, lint, no secrets, contract approvals, the `ai-assisted` label), and the C-27 admission table for every new direct dependency (package, intended package, publisher and source, maintainer history, licence, suggested by an AI assistant). It was first applied to `pyyaml` (RL-09).

## Secrets in the pipeline

- CI holds no deployment secrets. The tests run on fakes and the scripted FakeLLM, so no API key ever reaches a runner.
- `./secrets` is gitignored. `.dockerignore` is an allow-list, so secrets cannot enter an image (RL-08).
- gitleaks scans the whole history on every push.

## Evidence

- CI run 47801205629 (7 Dec 2026), branch `rinal/platform-devsecops`: all seven jobs green.
- Artifacts: `junit-verification-evidence` and `sbom-aibom`.
- Before-and-after evidence for each gate is in the remediation log ([supply-chain-remediation-log.md](supply-chain-remediation-log.md)), for example 4 → 0 unpinned references and 7 → 0 fixable HIGH vulnerabilities.

## Limits

- No gate can tell a malicious commit from a good one at a pinned SHA or digest. Pins make changes visible and reviewable; they do not vouch for the code.
- The admission rule catches packages that do not exist and young lookalikes. A patient squatter who builds history needs the human reviewer.
- Pull requests from forks get no secrets and a read-only token. That is GitHub's default, and we do not override it.

## AI-assisted development policy and review gate

The CI setup above supports the review of AI-assisted changes in three ways:

- the `ai-assisted` label, created by `protect-main.sh`;
- the admission table in the PR template;
- one required approving review on every PR. A code owner's approval is not required (checked 25 Dec 2026).
