#!/usr/bin/env bash
# Regenerate the hash-pinned lock (uv.lock) and the exported requirements files (C-20).
#
#   infra/scripts/lock.sh           # after editing dependencies in pyproject.toml
#   infra/scripts/lock.sh --check   # CI: fail if pyproject.toml, uv.lock and requirements/ disagree
#
# requirements/runtime.txt  what services install (Dockerfiles)
# requirements/dev.txt      runtime + test and lint tools (CI)
# Both carry a SHA-256 for every file, so `pip install --require-hashes` refuses anything else.
set -euo pipefail
cd "$(dirname "$0")/../.."

export_reqs() {  # $1 = output dir
  uv export -q --frozen --no-emit-project --no-dev --format requirements.txt \
    --no-header -o "$1/runtime.txt"
  uv export -q --frozen --no-emit-project --extra dev --format requirements.txt \
    --no-header -o "$1/dev.txt"
}

if [[ "${1:-}" == "--check" ]]; then
  uv lock --check || { echo "::error::uv.lock is out of date: run infra/scripts/lock.sh"; exit 1; }
  tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
  export_reqs "$tmp"
  for f in runtime.txt dev.txt; do
    if ! diff -q "$tmp/$f" "requirements/$f" >/dev/null; then
      echo "::error::requirements/$f does not match uv.lock: run infra/scripts/lock.sh"
      diff -u "requirements/$f" "$tmp/$f" | head -40
      exit 1
    fi
  done
  echo "lock OK: pyproject.toml, uv.lock and requirements/ agree"
  exit 0
fi

uv lock
mkdir -p requirements
export_reqs requirements
echo "updated uv.lock, requirements/runtime.txt and requirements/dev.txt"
echo "next: review the lock diff (C-27) and record the admission check for any new package"
