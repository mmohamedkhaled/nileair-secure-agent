#!/bin/sh
# Container entrypoint (K8, C-38). Owner: Rinal.
# The Anthropic SDK reads ANTHROPIC_API_KEY from the environment. Compose never sets it:
# it sets ANTHROPIC_API_KEY_FILE to a Docker secret, and this script loads it into the
# environment of the service process only, just before exec. The key is therefore in no
# Compose file, image layer or `docker inspect` output.
set -eu
if [ -n "${ANTHROPIC_API_KEY_FILE:-}" ]; then
  if [ ! -s "$ANTHROPIC_API_KEY_FILE" ]; then
    echo "nileair: secret named by ANTHROPIC_API_KEY_FILE is missing or empty" >&2
    exit 1
  fi
  ANTHROPIC_API_KEY="$(tr -d '\r\n' < "$ANTHROPIC_API_KEY_FILE")"
  export ANTHROPIC_API_KEY
  unset ANTHROPIC_API_KEY_FILE
fi
exec "$@"
