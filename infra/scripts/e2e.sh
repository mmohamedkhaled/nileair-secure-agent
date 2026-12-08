#!/usr/bin/env bash
# The end-to-end run on a laptop: the whole system in Docker Compose, with Postgres and the
# local Ollama models (infra/compose.e2e.yaml). TEST ONLY. Added 8 Dec 2026.
#
#   PYTHON=.venv/Scripts/python.exe infra/scripts/e2e.sh        # Windows (Git Bash)
#   PYTHON=.venv/bin/python infra/scripts/e2e.sh                  # Linux, macOS
#   infra/scripts/e2e.sh --down                                   # stop it and drop the data
#
# Needs Docker, and Ollama on the host with qwen2.5:7b and nomic-embed-text pulled.
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-python3}"
compose=(docker compose -f infra/compose.yaml -f infra/compose.e2e.yaml --profile app)
export MSYS_NO_PATHCONV=1

if [[ "${1:-}" == "--down" ]]; then
  "${compose[@]}" down -v
  exit 0
fi

PYTHON="$PY" infra/scripts/make-secrets.sh > /dev/null
# The Anthropic keys are not used with Ollama, but the entrypoint wants a non-empty file.
for key in anthropic_agent_api_key anthropic_extractor_api_key; do
  [[ -s "secrets/$key" ]] || echo "not-used-in-the-local-model-run" > "secrets/$key"
done
"$PY" infra/e2e/setup.py                       # test staff accounts and a partner key
"${compose[@]}" up -d --build
"$PY" infra/e2e/check.py
