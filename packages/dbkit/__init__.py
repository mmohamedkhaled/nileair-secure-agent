"""Postgres connections and migrations for the services' stores (K8; M1 Table 13).

Owner: Rinal (platform). Added for the Postgres migration, 8 Dec 2026.

- ``connect(service)`` opens a connection as that service's own role (``svc_<name>``), from
  K8 (``database_conninfo``), with the session time zone forced to UTC: the K6 audit hash
  covers timestamps as text, so a server default of Cairo time must never leak in (Rinal's
  lesson in svc-alerts).
- ``migrate(superuser, services_dir)`` applies each service's ``sql/NNN_*.sql`` once, in
  the order of ``MIGRATION_DIRS`` and then by file name, and records it in
  ``public.schema_migrations``. A file runs in one transaction: if it fails, nothing of it
  stays and it is not recorded. The files create their tables after
  ``SET ROLE nileair_admin``, so Rinal's default privileges give each service the access
  Table 13 lists. Only the one-shot ``db-migrate`` job holds the superuser password.
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg

from contracts.runtime import CI_DB_ROLE, Env, Service, database_conninfo, read_secret

# Stores a later file may depend on come first: D5 items before the staff decisions on them,
# facts (D2) before the booking service's read grant on them.
MIGRATION_DIRS = ("gateway", "staff", "intake", "retrieval", "harness", "webapp", "booking")

_LEDGER = """CREATE TABLE IF NOT EXISTS public.schema_migrations (
  name       text        PRIMARY KEY,
  applied_at timestamptz NOT NULL DEFAULT now()
)"""


def connect(service: Service, *, autocommit: bool = False) -> psycopg.Connection:
    """A connection as ``service``'s own role, in UTC. The conninfo holds a password: it is
    never logged."""
    return psycopg.connect(
        database_conninfo(service), autocommit=autocommit, options="-c TimeZone=UTC"
    )


def connect_ci(*, autocommit: bool = False) -> psycopg.Connection:
    """A connection as ``ci_pipeline``, the only role that writes the policy index D4 (C-19).
    Only the CI policy-ingest step holds its password."""
    info = " ".join(
        f"{k}={v}"
        for k, v in {
            "host": os.environ.get(Env.POSTGRES_HOST, "localhost"),
            "port": os.environ.get(Env.POSTGRES_PORT, "5432"),
            "dbname": os.environ.get(Env.POSTGRES_DB, "nileair"),
            "user": CI_DB_ROLE,
        }.items()
    )
    return psycopg.connect(
        info,
        password=read_secret(f"db_{CI_DB_ROLE}"),
        autocommit=autocommit,
        options="-c TimeZone=UTC",
    )


def pending(conn: psycopg.Connection, services_dir: Path) -> list[tuple[str, Path]]:
    conn.execute(_LEDGER)
    done = {row[0] for row in conn.execute("SELECT name FROM public.schema_migrations")}
    files = [
        (f"{d}/{f.name}", f)
        for d in MIGRATION_DIRS
        for f in sorted((services_dir / d / "sql").glob("*.sql"))
    ]
    return [(name, f) for name, f in files if name not in done]


def migrate(superuser: psycopg.Connection, services_dir: Path) -> list[str]:
    """Apply what is not applied yet; return the names applied, in order."""
    applied = []
    for name, path in pending(superuser, Path(services_dir)):
        sql = path.read_text(encoding="utf-8")
        with superuser.transaction():
            superuser.execute(sql)  # no parameters: several statements are allowed
            superuser.execute("RESET ROLE")
            superuser.execute("INSERT INTO public.schema_migrations (name) VALUES (%s)", (name,))
        applied.append(name)
    return applied
