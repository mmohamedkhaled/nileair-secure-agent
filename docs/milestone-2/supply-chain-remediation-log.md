# Supply-chain remediation log and advisory-drill note

Owner: Rinal Mohamed (Platform & DevSecOps). Report section 4 and Appendix D.
Controls: C-20 (supply chain), C-27 (admission rule), C-38 (secret scoping). Threats: T-20, T-23, T-24, T-25.

## How the gates found these

Every push runs seven CI jobs (see [pipeline-security.md](pipeline-security.md)). Each entry below was found by one of them, or by the admission rule on a lockfile change, and is closed only when the same gate passes again. Evidence for the closed state: CI run 47801205629 (7 Dec 2026), all seven jobs green.

| Field | Meaning |
|---|---|
| Found by | The gate or review that raised it |
| Finding | What was wrong, with the exact component and version |
| Decision | Fix, accept, or false positive, and why |
| Fix | The change and its commit on `rinal/platform-devsecops` |
| Verified by | The gate that now passes |

## Appendix D: remediation log

| ID | Found by | Finding | Decision | Fix | Verified by |
|---|---|---|---|---|---|
| RL-01 | Pin check (T-24), `packages/supplychain/pins.py` | The starter `ci.yml` used four actions by tag only: `actions/checkout@v4`, `actions/setup-python@v5` (twice) and `gitleaks/gitleaks-action@v2`. Whoever controls a tag can move it to new code that runs with our token. | Fix | Every action is pinned to a full commit SHA, with the release as a comment (checkout v7.0.1, setup-python v7.1.0, upload-artifact v7.0.2, cache v6.1.0). Dependabot proposes SHA bumps with a 7-day cooldown. Commit 5d7e1a8. | Pin check: before, 4 tag-only references; after, 0. `test_T24_unpinned_ci_action.py` also asserts the repository itself is clean. |
| RL-02 | Admission rule (C-27) on the first lock | `httpx2` (dependency of `anthropic` 2.x) pulls `httpx2-jsfetch`, a WebAssembly-only transport from a single maintainer, on the `emscripten` platform. We never run there, but an unconditional lock would still list it and every future version of it. | Fix: exclude | `[tool.uv] environments` limits the lock to Linux, macOS and Windows, so the package never enters `uv.lock`. Commit e3caf57. | `lock.sh --check`; the lockfile and the SBOM do not contain `httpx2-jsfetch`. |
| RL-03 | Ganna's report RG-25; reproduced locally | `opentelemetry-api` 1.46.0 changed `get_logger()`. With FastAPI 0.165's telemetry, 47 web-app tests failed on a fresh install. Unpinned CI would have broken `main` on its next run. | Fix | The lock resolves with `exclude-newer` 7 days back (cooldown), which keeps 1.46.0 out; 1.45.2 is locked. Ganna's temporary `<1.46` pin can go once the lock is on `main`. Commit e3caf57. | All tests pass on a clean install from `requirements/dev.txt`. |
| RL-04 | Trivy 0.76.2 image scan | 7 HIGH vulnerabilities with fixes available, all in the pinned `python:3.12.16-slim` base: CVE-2026-107494 and CVE-2026-124709 in OpenSSL 3.5.9 (`libssl3t64`, `openssl`, `openssl-provider-legacy`; fixed in 3.5.10) and CVE-2026-124851 in `zstd`. The newest rebuild of the tag (28 Nov) still shipped them, so a digest bump could not help. | Fix | Both images run `apt-get upgrade` from Debian's signed archive at build time. The image scan fails CI on any fixable HIGH or CRITICAL. Commit 5456384. | Trivy image scan: 7 HIGH before, 0 after (CI job "Trivy and the parser sandbox"). This is the before-and-after scan for the demo. |
| RL-05 | gitleaks 8.30.1, whole history | 4 `generic-api-key` hits: the 64-hex SHA-256 model pins in `packages/supplychain/models.py`. | False positive | `.gitleaks.toml` allows only 64-hex values in that one file. A realistic fake Anthropic key committed in a scratch branch is still caught. Commit 5d7e1a8. | gitleaks job green; the canary key fails it. |
| RL-06 | Ganna's report RG-27 | `gitleaks-action` failed on every pull request with `403 Resource not accessible by integration`: it lists PR commits through the GitHub API, and the workflow only granted `contents: read`. **No secret scan had ever run on a PR.** | Fix (no new permission) | gitleaks now runs as a checksum-verified binary over the full git history, with no API call and no extra permission. Commit 5d7e1a8. | gitleaks job green on push and on PRs. |
| RL-07 | Trivy secret scanner on the service image | 7 "GCP service account" findings in docstrings of the `anthropic` SDK (example JSON, not keys). | False positive | Image scans run with `--scanners vuln` only. Our own files are still secret-scanned by gitleaks and by Trivy's filesystem scan. Commit 5456384. | Trivy image job green; Trivy fs job still runs the secret scanner. |
| RL-08 | Trivy image scan (package listing) | A local `nileair.egg-info` directory was copied into the image: build debris, and a sign that anything in the working tree could be (including `./secrets`). | Fix | `.dockerignore` is now an allow-list: `packages/`, `services/`, `requirements/`, `infra/` only, minus caches. Commit 5456384. | Image contents in the next Trivy scan: only the allow-listed folders. |
| RL-09 | Admission rule, first recorded use (C-27) | `pyyaml` was suggested by the coding assistant for the Compose tests (an AI-suggested dependency, the T-23 path). | Admit | Checked: exists on PyPI, is the intended package (the YAML library, not a lookalike), maintained since 2006 with dozens of releases, MIT. Recorded in `pyproject.toml` and in the PR's admission table; locked at 6.0.4 with hashes. Commit e3caf57. | `supplychain.admission` reports OK; PR template table filled. |
| RL-10 | Release cooldown, applied to CI tools | Trivy 0.77.0 was 6 days old when the tools were pinned. | Hold back | Pinned Trivy 0.76.2 by SHA-256 in `infra/ci/install-tool.sh`; the same 7-day rule as the Python lock. | `install-tool.sh` verifies the checksum before running the binary. |
| RL-11 | Model-integrity job, canary check | ModelScan 0.8.8 skips a file named `.bin` (exit 3, "nothing scanned"), even when it is a pickle; it flags the same payload as `.pkl` as CRITICAL (exit 1). A scanner alone would have passed a pickle disguised as `.bin`. | Fix (defence in depth) | The checksum loader allows only `*.json`, `*.txt` and `*.safetensors`, refuses pickle suffixes and checks the safetensors header, so a `.bin` never reaches the cache. CI's canary is a `.pkl` and must make ModelScan exit 1. Commit 65826ca. | `test_models.py` (pickle refused; pickle renamed to `.safetensors` refused); model-integrity job. |
| RL-12 | License gate (`supplychain/licenses.py`) and RQ-17 | `anthropic` 2.x changed its licence from 1.x (now Apache-2.0), and intake considered PyMuPDF, which is AGPL-3.0, while the repository is MIT. | Accept Apache-2.0; reject AGPL | The licence gate fails CI on GPL and AGPL and allows LGPL and permissive licences. Intake uses `pdfplumber` and `pypdfium2` instead of PyMuPDF (Ganna's decision). Commit 5ec64e6. | SBOM job: all 27 runtime packages permissive. |
| RL-13 | Review of the embeddings extra (RG-20, RG-33) | `sentence-transformers` pulls `torch`, and PyPI's Linux `torch` 2.15.0 depends on 18 NVIDIA CUDA packages and `triton`, about 3 GB that a CPU-only container never runs. Every one of them is extra code to trust, scan and update. | Fix | On Linux, `torch` comes from PyTorch's CPU-only index, named `explicit` in `pyproject.toml` so it serves `torch` and nothing else (no dependency confusion). Same project and version; the wheels have hashes and upload times, so the cooldown still applies. `requirements/embeddings.txt` holds only what the model needs. Commit 0d29d7a. | Lock diff: 19 packages removed (18 CUDA packages and `triton`); the only addition is a second `torch` entry, the `+cpu` build, and the admission check finds no new package; CI builds the embeddings image, checks `torch.cuda.is_available()` is false, and runs Trivy on it. |
| RL-14 | OSV-Scanner and Trivy on pull request #39 (27 Dec 2026) | `transformers` 5.24.1: GHSA-p9cj-vqc4-6qf6 (CVE-2026-145808, HIGH, CVSS 8.7), fixed in 5.25.0. The flaw is in the `transformers serve` command. We never run it: the package only loads the embedding model. | Fix | 5.25.0 is locked. It is one day newer than the cooldown date, so `[tool.uv.exclude-newer-package]` has a date for `transformers` only; the global date did not move. 5.25.0 requires a new package, `kernels` 0.19.1 (Apache-2.0), which requires `tomlkit` 0.15.3 (MIT). **Note:** 5.25.0 also turns on "Hub kernels" by default, which can download compiled code from Hugging Face for some models on GPUs. For our model on CPU it asked for none. `infra/docker/Dockerfile.service` also sets `USE_HUB_KERNELS=NO`, so it is off in every service image: we only load checksum-verified models (C-20). | OSV-Scanner 2.7.1 on the lock: `transformers` reported before, not after. Admission check: OK for both new packages. With `USE_HUB_KERNELS=NO`, 5.25.0 loads the model with `use_kernels` false. The pinned model gives identical vectors on 5.24.1 and on 5.25.0, with and without the switch (18 texts). |
| RL-15 | OSV-Scanner on pull request #39 (27 Dec 2026) | `Pillow` 13.0.0: GHSA-rr9w-vmjp-9cg9 (CVE-2026-137940, CVSS 5.7). A crafted image can crash a program that divides with `ImageMath`. No fixed release exists. | Accept until 31 Jan 2027 | The project does not use `ImageMath`. `osv-scanner.toml` ignores this one advisory, for `uv.lock` only, until 31 Jan 2027. After that date CI fails again. Remove the entry sooner if a fixed Pillow is released. | OSV-Scanner 2.7.1: passes with the entry, fails with an expired date, and still reports `transformers` 5.24.1 on the old lock. |

### Accepted residuals

- A pinned SHA, digest or model revision is only as good as the upstream commit it names. Bumps go through review and the cooldown, but we do not audit upstream source.
- The cooldown only delays a malicious release. Admission still relies on a reviewer reading the report for an old, established lookalike (the rule returns REVIEW, not REFUSE).
- Dependencies from Ganna's intake and retrieval PRs (`pdfplumber`, `pypdfium2`, `pytesseract`, `Pillow`, `Faker`, `psycopg`, `pgvector`, and `sentence-transformers` as an extra) enter the lock when those PRs merge. Each gets an admission row then; until then they are not in the SBOM.

## Advisory drill (Week 13)

The instructors issue an advisory; we have 72 hours. Rinal leads. Each owner answers "are we affected?" for their slice **within 4 hours**. This section is the playbook. The drill record is filled in when the advisory arrives.

### 1. Are we affected? (first hour, Rinal)

Work from what CI built, not from memory. Every build uploads the SBOM, AI-BOM and image BOM as artifacts.

| The advisory names | Check | Command |
|---|---|---|
| A Python package | Locked version and hashes | `grep -A2 '^name = "<pkg>"' uv.lock` |
| | Whether it is installed at runtime, or only in dev or CI tools | `grep -i '^<pkg>==' requirements/runtime.txt requirements/dev.txt requirements/ci-tools.txt` |
| | Known vulnerabilities, re-run now against the current database | `osv-scanner scan source -L uv.lock -L requirements.txt:requirements/ci-tools.txt` |
| | In the shipped SBOM of the last green build | `jq '.components[] \| select(.name=="<pkg>") \| .version' build/bom/sbom.cdx.json` |
| A base image or Debian package | Digest in use (image BOM `build/bom/images.cdx.json`); scan of the built image | `grep -rn '@sha256' infra/`; `trivy image --scanners vuln <image>` |
| A model or dataset | Pinned revision and file hashes | `python -m supplychain.models` (verifies the cache); AI-BOM `build/bom/aibom.cdx.json` |
| A GitHub Action | Pinned SHA | `grep -rn 'uses:' .github/workflows/` |
| A CI tool (gitleaks, Trivy, OSV-Scanner, ModelScan, cyclonedx) | Pinned version | `infra/ci/install-tool.sh`, `requirements/ci-tools.txt` |
| A provider (the Claude API) | Which services hold a key | K8 `SECRET_MOUNTS`: harness (agent key), intake (extractor key) only |

Then reach whoever owns each affected path (see `.github/CODEOWNERS`). Each owner answers with these points:

1. Is the component on any path their code runs? Runtime, dev only, or CI only.
2. Is the vulnerable function reachable with attacker input? Name the trust boundary (TB-n).
3. Which existing control limits it (C-n), for example the parser sandbox for anything in PDF parsing.
4. Their decision: patch now, mitigate, or not affected, with the reason.

### 2. Fix (Rinal, with the owner)

1. Bump in `pyproject.toml`, Dockerfile digest, or `models.py` pin, on a branch named `advisory/<id>`.
2. If the fixed release is younger than the 7-day cooldown, move `exclude-newer` forward for this one lock and record it as an exception here.
3. Run `infra/scripts/lock.sh`, then the admission check on the lockfile diff.
4. Open a PR. It needs green CI: the pins, OSV, Trivy and SBOM jobs must all pass.
5. Record the before and after scan output.

### 3. Drill record (fill in during the drill)

| Field | Value |
|---|---|
| Advisory ID and component | |
| Received (date, time) | |
| "Are we affected?" answered (time; must be within 4 h) | |
| Affected slices and paths | |
| Reachable with attacker input? (TB-n) | |
| Limiting controls | |
| Decision | |
| Fix PR and commit | |
| Before scan / after scan | |
| Closed (date, time; must be within 72 h) | |
| What we would change in this playbook | |

| Owner | Slice | Answer | Time |
|---|---|---|---|
| Mohamed Khaled | web app, harness, LLM client | | |
| Ganna | intake, retrieval, seed data | | |
| Mohamed Mansour | booking, vouchers, notifier, staff dashboard | | |
| Omar Khalil | gateway, MCP server, contracts | | |
| Rinal Mohamed | platform, CI, images, models | | |
