"""The one-shot ``db-migrate`` job: ``python -m dbkit.migrate``. Owner: Rinal (platform).

Runs in Compose after Postgres is initialised and before the services start. It connects as
the superuser (secret ``postgres_superuser_password``, mounted into this job only) and
applies every service's SQL from ``NILEAIR_SERVICES_DIR`` (default ``/app/services``). No
service ever holds this password.
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg

from contracts.runtime import Env, read_secret
from dbkit import migrate

SUPERUSER_SECRET = "postgres_superuser_password"  # noqa: S105 - a file name, not a secret


def main() -> int:
    services = Path(os.environ.get("NILEAIR_SERVICES_DIR", "/app/services"))
    info = " ".join(
        f"{k}={v}"
        for k, v in {
            "host": os.environ.get(Env.POSTGRES_HOST, "localhost"),
            "port": os.environ.get(Env.POSTGRES_PORT, "5432"),
            "dbname": os.environ.get(Env.POSTGRES_DB, "nileair"),
            "user": "postgres",
        }.items()
    )
    with psycopg.connect(
        info, password=read_secret(SUPERUSER_SECRET), autocommit=True, options="-c TimeZone=UTC"
    ) as su:
        applied = migrate(su, services)
    print(f"db-migrate: applied {len(applied)}: {', '.join(applied) or 'nothing new'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
