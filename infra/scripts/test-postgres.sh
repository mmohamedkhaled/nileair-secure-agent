#!/usr/bin/env bash
# Start the Postgres the Postgres-backed tests run against (K8, C-29, C-33). Owner: Rinal;
# extracted from CI's inline step so CI and a developer machine start the same database.
#
#   infra/scripts/test-postgres.sh          # start (or restart) container nileair-test-pg
#   infra/scripts/test-postgres.sh --stop   # remove it
#
# The pinned Compose image, initialised by infra/postgres/init with the secrets from
# make-secrets.sh, each mounted one by one as Compose does. Then run the tests with
#   NILEAIR_TEST_PG=1 POSTGRES_HOST=127.0.0.1 NILEAIR_SECRETS_DIR=secrets pytest
# Works in CI (Linux) and in Git Bash on Windows (paths go through cygpath there).
set -euo pipefail
cd "$(dirname "$0")/../.."
NAME=nileair-test-pg
IMAGE="pgvector/pgvector:0.8.7-pg16-trixie@sha256:c28c0b700f3f1b5eec14082b31ad6e7c8a566d14386323609c615315e7c0ffc8"

docker rm -f "$NAME" >/dev/null 2>&1 || true
[[ "${1:-}" == "--stop" ]] && exit 0

infra/scripts/make-secrets.sh > /dev/null
host_path() {  # what docker accepts for a bind mount on this machine
  if command -v cygpath >/dev/null 2>&1; then cygpath -m "$PWD/$1"; else echo "$PWD/$1"; fi
}
mounts=()
for f in secrets/postgres_superuser_password secrets/db_*; do
  mounts+=(-v "$(host_path "$f"):/run/secrets/$(basename "$f"):ro")
done
MSYS_NO_PATHCONV=1 docker run -d --name "$NAME" -p 127.0.0.1:5432:5432 "${mounts[@]}" \
  -v "$(host_path infra/postgres/init):/docker-entrypoint-initdb.d:ro" \
  -e POSTGRES_USER=postgres -e POSTGRES_DB=nileair \
  -e POSTGRES_PASSWORD_FILE=/run/secrets/postgres_superuser_password \
  -e POSTGRES_INITDB_ARGS="--auth-host=scram-sha-256 --auth-local=peer" \
  "$IMAGE" > /dev/null
for _ in $(seq 90); do
  # Ready only after the init scripts ran: the entrypoint restarts the server once.
  if docker logs "$NAME" 2>&1 | grep -q "PostgreSQL init process complete" \
    && docker exec "$NAME" pg_isready -q -h 127.0.0.1 -U postgres -d nileair; then
    echo "postgres ready on 127.0.0.1:5432 ($NAME)"
    exit 0
  fi
  sleep 1
done
docker logs "$NAME"
exit 1
