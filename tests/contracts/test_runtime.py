"""K8 runtime conventions: names, secret scoping and secret reading."""

import pytest

from contracts import runtime as k8
from contracts.runtime import Env, Secret, SecretMissing, Service


def test_existing_names_are_unchanged():
    # Consumers built against these before the freeze; K8 may only add.
    assert Service.WEBAPP == "svc-webapp"
    assert Service.GATEWAY == "svc-gateway"
    assert k8.db_role(Service.BOOKING) == "svc_booking"
    assert k8.SECRETS_DIR == "/run/secrets"
    assert Env.POSTGRES_DB == "POSTGRES_DB"


def test_signing_key_reaches_only_the_web_app_and_public_key_only_the_gateway():
    assert k8.SECRET_MOUNTS[Secret.TOKEN_SIGNING_KEY] == {Service.WEBAPP}
    assert k8.SECRET_MOUNTS[Secret.TOKEN_SIGNING_PUB] == {Service.GATEWAY}
    assert k8.SECRET_MOUNTS[Secret.MCP_GATEWAY_IDENTITY] == {Service.GATEWAY, Service.MCP}


def test_every_db_password_is_mounted_into_its_own_service_only():
    for s in Service:
        if s in k8.SERVICES_WITHOUT_DB:
            continue
        assert k8.SECRET_MOUNTS[k8.db_password_secret(s)] == {s}


def test_the_parser_sandbox_has_no_role_and_no_secret():
    with pytest.raises(ValueError):
        k8.db_password_secret(Service.PARSER_SANDBOX)
    assert all(Service.PARSER_SANDBOX not in who for who in k8.SECRET_MOUNTS.values())


def test_read_secret_strips_newline_and_never_shows_the_value(tmp_path, monkeypatch):
    monkeypatch.setenv(Env.SECRETS_DIR, str(tmp_path))
    (tmp_path / "db_svc_gateway").write_text("s3cret-value\n")
    assert k8.read_secret("db_svc_gateway") == "s3cret-value"
    (tmp_path / "empty").write_text("\n")
    with pytest.raises(SecretMissing) as e:
        k8.read_secret("empty")
    assert "s3cret" not in str(e.value)
    with pytest.raises(SecretMissing):
        k8.read_secret("absent")


@pytest.mark.parametrize("bad", ["", "../etc/passwd", "a/b", ".hidden"])
def test_secret_names_cannot_escape_the_directory(bad):
    with pytest.raises(ValueError):
        k8.secret_path(bad)


def test_conninfo_uses_the_service_role_and_quotes_the_password(tmp_path, monkeypatch):
    monkeypatch.setenv(Env.SECRETS_DIR, str(tmp_path))
    monkeypatch.setenv(Env.POSTGRES_HOST, "postgres")
    (tmp_path / "db_svc_intake").write_text("pa ss'word")
    info = k8.database_conninfo(Service.INTAKE)
    assert "user='svc_intake'" in info
    assert "host='postgres'" in info
    assert "password='pa ss\\'word'" in info


def test_sandbox_job_ids():
    assert k8.SANDBOX_JOB_ID.match("upload_0123abcd")
    assert not k8.SANDBOX_JOB_ID.match("../../etc")
    assert not k8.SANDBOX_JOB_ID.match("short")
