## What this changes

<!-- One or two sentences. Link the work-package item. -->

## Threats and controls touched

<!-- e.g. T-12 / C-20. Update the traceability matrix if a test or control changed. -->

## Checklist

- [ ] Tests pass locally with no API key (`pytest`), and `ruff check .` and `ruff format --check .` are clean
- [ ] No secrets, real personal data or student IDs in the diff
- [ ] If a contract in `packages/contracts/` changed after the 20 Nov freeze: every consumer has approved
- [ ] AI-assisted code was reviewed line by line by the author, and the PR has the `ai-assisted` label

## New or changed dependencies (C-27 admission rule)

<!-- Delete this section if pyproject.toml, uv.lock and requirements/ are unchanged. -->

CI's **admission check** lists every package this PR adds to `uv.lock`, including transitive ones, with its PyPI history. It fails on a name that does not exist (slopsquatting, T-23) or a young lookalike of a known package (typosquatting, T-20). For each **new direct dependency** the author fills in, and the reviewer re-checks:

| Package | Exists on PyPI, and is the package we meant | Publisher and source repository | Maintainer history (first release, number of releases) | Licence | Suggested by an AI assistant? |
|---|---|---|---|---|---|
| | | | | | |

- [ ] I ran `infra/scripts/lock.sh`, and the lockfile diff contains only what I expected
- [ ] The admission note is recorded beside the dependency in `pyproject.toml` (see the existing entries)
- [ ] Reviewer: I read the admission table and the CI admission report, and agree
