#!/usr/bin/env bash
# Demo segment 6 (Rinal): the supply-chain gates, live, in about 30 seconds. No Docker, no
# network, no API key. Run from anywhere:   infra/scripts/demo-supply-chain.sh
#
# 1. Before and after (RL-01, T-24): the starter ci.yml from before commit 5d7e1a8 used four
#    actions by tag; the pin check fails it. Today's repository passes.
# 2. The three canaries (T-20, T-23, T-24), with what each one observed.
# 3. The AI-BOM: the embedding model by commit and SHA-256, the generation models and their
#    provider, the datasets, and the MCP tool-manifest hash.
set -uo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-.venv/bin/python}"
export PYTHONPATH=packages:services
step() { printf '\n\033[1m== %s\033[0m\n' "$1"; }

step "1a. BEFORE: the starter workflow (git show 5d7e1a8^:.github/workflows/ci.yml)"
before="$(mktemp -d)"; trap 'rm -rf "$before"' EXIT
mkdir -p "$before/.github/workflows"
git show 5d7e1a8^:.github/workflows/ci.yml > "$before/.github/workflows/ci.yml"
"$PY" -m supplychain.pins "$before"
step "1b. AFTER: this repository"
"$PY" -m supplychain.pins .

step "2. Canaries: swapped model weights and a typosquat (T-20), a hallucinated package (T-23), a tag-only action (T-24)"
"$PY" -m pytest -q -p no:cacheprovider -rA \
  tests/verification/test_T20_typosquat_or_swapped_model.py \
  tests/verification/test_T23_slopsquatted_dependency.py \
  tests/verification/test_T24_unpinned_ci_action.py 2>&1 | grep -E 'PASSED|FAILED|passed|failed'

step "3. AI-BOM (build/bom/aibom.cdx.json)"
"$PY" -m supplychain.bom --out build/bom > /dev/null
"$PY" - <<'PY'
import json
bom = json.load(open("build/bom/aibom.cdx.json"))
for c in bom["components"]:
    print(f"  {c['type']:<24} {c.get('group', '') + '/' if c.get('group') else ''}{c['name'][:48]:<48} {str(c.get('version', ''))[:16]}")
for s in bom.get("services", []):
    print(f"  {'service':<24} {s['name']:<48} {s['endpoints'][0]}")
PY
