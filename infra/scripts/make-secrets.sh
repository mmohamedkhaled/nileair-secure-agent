#!/usr/bin/env bash
# Create every secret file K8 names, in ./secrets (gitignored; C-38). Owner: Rinal.
#
#   infra/scripts/make-secrets.sh            # creates what is missing, never overwrites
#   infra/scripts/make-secrets.sh --rotate   # replaces generated secrets (not API keys)
#
# Random values come from the OS CSPRNG. The two Anthropic API keys cannot be generated:
# paste each one into its file yourself, from its own provider project with a spend cap
# (C-14, RQ-18). Until then the services that need them refuse to start.
#
# Permissions: the directory is 0700, so other users on this machine cannot reach the files;
# the files are 0644 because Compose bind-mounts them as they are and the services run as
# non-root users (uid 10001, postgres uid 999) that must read them.
set -euo pipefail
cd "$(dirname "$0")/../.."
dir="secrets"
rotate="${1:-}"
umask 022
mkdir -p "$dir" && chmod 700 "$dir"

rand() { "${PYTHON:-python3}" -c 'import secrets; print(secrets.token_urlsafe(32))'; }

write() {  # name, value
  local f="$dir/$1"
  if [[ -s "$f" && "$rotate" != "--rotate" ]]; then echo "kept     $f"; return; fi
  printf '%s\n' "$2" > "$f" && chmod 644 "$f" && echo "wrote    $f"
}

write postgres_superuser_password "$(rand)"
for role in svc_webapp svc_harness svc_gateway svc_mcp svc_intake svc_retrieval svc_booking \
            svc_staff svc_alerts ci_pipeline; do
  write "db_$role" "$(rand)"
done
write mcp_gateway_identity "$(rand)"

if [[ ! -s "$dir/token_signing.key" || "$rotate" == "--rotate" ]]; then
  PYTHONPATH=packages "${PYTHON:-python3}" -m contracts.token keygen "$dir" >/dev/null
  chmod 644 "$dir/token_signing.key" "$dir/token_signing.pub"
  echo "wrote    $dir/token_signing.key and .pub (K1 signing pair)"
else
  echo "kept     $dir/token_signing.key"
fi

# Added 8 Dec 2026 (Postgres branch; RG-31, R-M1 to R-M3): the caller keys of the internal
# doors, the partner and staff account files, and the ops feed's signing pair.
for name in intake_caller_key retrieval_caller_key notify_caller_key; do
  write "$name" "$(rand)"
done
if [[ ! -s "$dir/partner_keys.json" ]]; then
  echo '{}' > "$dir/partner_keys.json" && chmod 644 "$dir/partner_keys.json"
  echo "wrote    $dir/partner_keys.json  (no partners yet: python -m intake.partners issue-key <id> --store $dir/partner_keys.json)"
fi
if [[ ! -s "$dir/staff_accounts.json" ]]; then
  echo '{"accounts": []}' > "$dir/staff_accounts.json" && chmod 644 "$dir/staff_accounts.json"
  echo "wrote    $dir/staff_accounts.json  (no staff yet: python -m staff.accounts add <id> <name> <role>)"
fi
if [[ ! -s "$dir/opsfeed_signing.key" ]]; then
  NILEAIR_SECRETS_DIR="$dir" "${PYTHON:-python3}" -c     "import sys; sys.path[:0] = ['services', 'packages']; from opsfeed.main import keygen; keygen()" > /dev/null
  chmod 644 "$dir/opsfeed_signing.key" "$dir/opsfeed_signing.pub"
  echo "wrote    $dir/opsfeed_signing.key and .pub (ops feed signing pair, C-21)"
fi

for key in anthropic_agent_api_key anthropic_extractor_api_key; do
  if [[ ! -e "$dir/$key" ]]; then
    : > "$dir/$key" && chmod 644 "$dir/$key"
    echo "EMPTY    $dir/$key  <- paste the key for this project (it has its own spend cap)"
  fi
done
echo "done. Never commit ./secrets; gitleaks runs on every push."
