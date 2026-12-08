"""Helpers for the tests that run against the real Postgres (``NILEAIR_TEST_PG=1``).

The database is the one ``infra/scripts/test-postgres.sh`` starts: Rinal's roles and schemas
from ``infra/postgres/init``, the secrets from ``make-secrets.sh``. The migrations of every
service (``dbkit.MIGRATION_DIRS``) are applied once per test session. Each test starts from
empty tables: ``wipe`` removes rows as the superuser, switching triggers off only to clear
the append-only audit log, which no service role can do (C-33).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

ENABLED = os.environ.get("NILEAIR_TEST_PG") == "1"
needs_pg = pytest.mark.skipif(not ENABLED, reason="needs the Postgres from infra/postgres")
SERVICES_DIR = Path(__file__).resolve().parents[1] / "services"
_migrated = False


def superuser():
    import psycopg

    from contracts.runtime import read_secret

    host = os.environ.get("POSTGRES_HOST", "localhost")
    return psycopg.connect(
        f"host={host} dbname=nileair user=postgres",
        password=read_secret("postgres_superuser_password"),
        autocommit=True,
        options="-c TimeZone=UTC",
    )


def migrated() -> None:
    """Apply every service's SQL once per session."""
    global _migrated
    if not _migrated:
        import dbkit

        with superuser() as su:
            dbkit.migrate(su, SERVICES_DIR)
        _migrated = True


def wipe(*tables: str) -> None:
    """Empty these tables (``schema.table``), audit log included."""
    with superuser() as su:
        su.execute("SET session_replication_role = replica")
        for table in tables:
            su.execute(f"DELETE FROM {table}")  # noqa: S608 - test-only, fixed names
        su.execute("SET session_replication_role = DEFAULT")
