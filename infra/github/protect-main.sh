#!/usr/bin/env bash
# Branch protection for main (C-19, C-20, C-27; work plan "Team rules"). Owner: Rinal.
# Needs a repository ADMIN (the repo owner, Mohamed Khaled): Rinal has write access only.
#
#   gh auth status            # must be the admin account
#   infra/github/protect-main.sh mmohamedkhaled/nileair-secure-agent
#
# What it sets on main:
# - every PR needs green CI: all jobs of ci.yml and the C-19 policy-review check;
# - one approving review, from the code owner of every directory touched (CODEOWNERS);
#   a PR touching policy/ needs two (the policy-review check counts them);
# - new commits dismiss earlier approvals; conversations must be resolved;
# - no force-push, no deletion; the rules apply to admins too;
# - creates the "ai-assisted" label (work plan: label AI-assisted PRs).
set -euo pipefail
repo="${1:?owner/repo}"

gh api -X PUT "repos/$repo/branches/main/protection" --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "checks": [
      {"context": "lint and tests"},
      {"context": "pins, lockfile, admission and OSV-Scanner"},
      {"context": "SBOM, AI-BOM and licence report"},
      {"context": "gitleaks (whole history)"},
      {"context": "Trivy and the parser sandbox (C-29)"},
      {"context": "model checksum and ModelScan (T-20, T-25)"},
      {"context": "two reviewers"}
    ]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "required_approving_review_count": 1,
    "require_code_owner_reviews": true,
    "dismiss_stale_reviews": true
  },
  "required_conversation_resolution": true,
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
echo "branch protection set on $repo:main"

gh label create ai-assisted --repo "$repo" --color 5319e7 \
  --description "An AI assistant wrote code in this PR; the reviewer read every line (C-27)" \
  2>/dev/null || echo "label ai-assisted already exists"
gh api "repos/$repo/branches/main/protection" --jq \
  '{checks: [.required_status_checks.checks[].context], reviews: .required_pull_request_reviews.required_approving_review_count, code_owners: .required_pull_request_reviews.require_code_owner_reviews, admins: .enforce_admins.enabled}'
