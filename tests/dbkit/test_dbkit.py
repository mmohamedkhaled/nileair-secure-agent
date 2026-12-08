"""dbkit against the real Postgres: role connections in UTC, migrations applied once."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import needs_pg, superuser  # noqa: E402

import dbkit  # noqa: E402
from contracts.runtime import Service  # noqa: E402

pytestmark = needs_pg


def _sql(folder: Path, name: str, body: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(body, encoding="utf-8")


@pytest.fixture
def scratch_schema():
    yield
    with superuser() as su:
        su.execute("DROP TABLE IF EXISTS webapp_state.dbkit_probe")
        su.execute("DELETE FROM public.schema_migrations WHERE name LIKE 'webapp/9%'")


def test_a_service_connection_uses_its_own_role_in_utc():
    with superuser() as su:  # a database default that is not UTC, as on a Cairo server
        su.execute("ALTER DATABASE nileair SET timezone = 'Africa/Cairo'")
    try:
        with dbkit.connect(Service.GATEWAY) as conn:
            user, zone = conn.execute("SELECT current_user, current_setting('TimeZone')").fetchone()
        assert (user, zone) == ("svc_gateway", "UTC")
    finally:
        with superuser() as su:
            su.execute("ALTER DATABASE nileair RESET timezone")


def test_migrations_apply_once_in_order_as_the_schema_owner(tmp_path, scratch_schema):
    services = tmp_path / "services"
    create = (
        "SET ROLE nileair_admin;\nCREATE TABLE webapp_state.dbkit_probe (n int);\nRESET ROLE;\n"
    )
    _sql(services / "webapp" / "sql", "901_probe.sql", create)
    _sql(services / "webapp" / "sql", "902_probe.sql",
         "INSERT INTO webapp_state.dbkit_probe VALUES (2);\n")  # fmt: skip
    with superuser() as su:
        assert dbkit.migrate(su, services) == ["webapp/901_probe.sql", "webapp/902_probe.sql"]
        assert dbkit.migrate(su, services) == []  # recorded: never applied twice
        owner = su.execute(
            "SELECT tableowner FROM pg_tables WHERE tablename = 'dbkit_probe'"
        ).fetchone()[0]
    assert owner == "nileair_admin"  # so Rinal's default privileges apply
    with dbkit.connect(Service.WEBAPP) as conn:  # svc_webapp reads it through those defaults
        assert conn.execute("SELECT n FROM webapp_state.dbkit_probe").fetchall() == [(2,)]


def test_a_failing_migration_is_rolled_back_and_not_recorded(tmp_path, scratch_schema):
    services = tmp_path / "services"
    _sql(services / "webapp" / "sql", "903_broken.sql",
         "SET ROLE nileair_admin;\nCREATE TABLE webapp_state.dbkit_probe (n int);\n"
         "SELECT no_such_function();\n")  # fmt: skip
    with superuser() as su, pytest.raises(Exception, match="no_such_function"):
        dbkit.migrate(su, services)
    with superuser() as su:
        assert su.execute("SELECT to_regclass('webapp_state.dbkit_probe')").fetchone()[0] is None
        done = su.execute(
            "SELECT count(*) FROM public.schema_migrations WHERE name LIKE 'webapp/9%'"
        )
        assert done.fetchone()[0] == 0


def test_the_db_migrate_job_applies_the_services_sql(tmp_path, scratch_schema, monkeypatch, capsys):
    from dbkit.migrate import main

    _sql(tmp_path / "webapp" / "sql", "904_probe.sql",
         "SET ROLE nileair_admin;\nCREATE TABLE webapp_state.dbkit_probe (n int);\n")  # fmt: skip
    monkeypatch.setenv("NILEAIR_SERVICES_DIR", str(tmp_path))
    assert main() == 0
    assert "webapp/904_probe.sql" in capsys.readouterr().out
