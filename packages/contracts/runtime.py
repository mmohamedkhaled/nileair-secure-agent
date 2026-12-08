"""K8 - Runtime conventions. Provider: Rinal. Consumers: everyone.

Status: confirmed 7 Dec 2026. Everything added after the 20 Nov freeze is additive: no
existing name or value changed, so no consumer has to change code.

Service names double as Compose service names, database roles (one per service) and
secret-file prefixes. Keep this file the single source of truth: ``infra/compose.yaml``
and ``infra/postgres/init/`` are checked against it by ``tests/infra``.

Secrets (C-38)
    Every secret is a file. In Compose it is a Docker secret under ``/run/secrets``; local
    runs use ``./secrets`` (gitignored). ``SECRET_MOUNTS`` says which services may see each
    one, and the Compose file must mount it into exactly those. Read secrets with
    ``read_secret``; never copy one into an environment variable, a log line or an image.

Databases
    One Postgres role per service (``db_role``), with its password in the secret
    ``db_password_secret(service)``. ``SERVICES_WITHOUT_DB`` have no role at all; the parser
    sandbox in particular must never get one (C-29).

Parser sandbox (C-29, RG-19)
    The sandbox has no network, so intake talks to it through two volumes. Intake writes
    ``<job>.bin`` (the upload) and then ``<job>.req.json`` (``{"kind", "max_pages"}``) into
    the inbox; the sandbox writes ``<job>.json`` (``ParseResult`` JSON) or, if parsing
    failed, ``<job>.failed`` (a short reason) into the outbox. Each file is written under a
    temporary name and renamed, so a reader never sees half a file. Intake deletes a job's
    files once it has the result. ``<job>`` matches ``SANDBOX_JOB_ID``.
"""

from __future__ import annotations

import os
import re
from enum import StrEnum
from pathlib import Path


class Service(StrEnum):
    WEBAPP = "svc-webapp"
    HARNESS = "svc-harness"
    GATEWAY = "svc-gateway"
    MCP = "svc-mcp"
    INTAKE = "svc-intake"
    RETRIEVAL = "svc-retrieval"
    BOOKING = "svc-booking"
    NOTIFY = "svc-notify"
    STAFF = "svc-staff"
    OPSFEED = "svc-opsfeed"
    # Added 7 Dec 2026 (Rinal):
    ALERTS = "svc-alerts"  # C-25 alert runner and audit-head export
    PARSER_SANDBOX = "svc-parser-sandbox"  # C-29: no network, no database role


# Logical services that run inside another service's container for now. The harness runs
# in-process in the web app (RQ-28), so its secrets are mounted into svc-webapp.
HOSTED_IN: dict[Service, Service] = {Service.HARNESS: Service.WEBAPP}

# Services that never get a database role.
SERVICES_WITHOUT_DB: frozenset[Service] = frozenset(
    {Service.PARSER_SANDBOX, Service.NOTIFY, Service.OPSFEED}
)

# CI writes the policy index (D4) under its own role; it is not a running service (C-19).
CI_DB_ROLE = "ci_pipeline"


def db_role(service: Service) -> str:
    """Postgres role for a service, e.g. svc-booking -> svc_booking."""
    return service.value.replace("-", "_")


def db_password_secret(service: Service) -> str:
    """Name of the secret file holding a service's database password."""
    if service in SERVICES_WITHOUT_DB:
        raise ValueError(f"{service} has no database role")
    return f"db_{db_role(service)}"


SECRETS_DIR = "/run/secrets"  # Docker secrets mount; local runs use ./secrets
LOCAL_SECRETS_DIR = "secrets"


class Secret(StrEnum):
    """Secret file names other than database passwords. Values never go in Git."""

    TOKEN_SIGNING_KEY = "token_signing.key"  # file names, not secrets
    TOKEN_SIGNING_PUB = "token_signing.pub"
    AGENT_API_KEY = "anthropic_agent_api_key"
    EXTRACTOR_API_KEY = "anthropic_extractor_api_key"
    MCP_GATEWAY_IDENTITY = "mcp_gateway_identity"
    # Added 8 Dec 2026 (Postgres branch; RG-31, R-M1 to R-M3):
    INTAKE_CALLER_KEY = "intake_caller_key"  # the web app's key for intake's receipt door
    RETRIEVAL_CALLER_KEY = "retrieval_caller_key"  # the gateway's key for the search door
    PARTNER_KEYS = "partner_keys.json"  # hashes of partner upload keys (C-26)
    STAFF_ACCOUNTS = "staff_accounts.json"  # password hashes and TOTP secrets (C-18)
    OPSFEED_SIGNING_KEY = "opsfeed_signing.key"  # the ops feed signs events (C-21)
    OPSFEED_SIGNING_PUB = "opsfeed_signing.pub"  # the booking service verifies them
    NOTIFY_CALLER_KEY = "notify_caller_key"  # who may ask svc-notify to send email (C-10)


# Which services may see each secret (C-38). The Compose file must match this exactly.
SECRET_MOUNTS: dict[str, frozenset[Service]] = {
    Secret.TOKEN_SIGNING_KEY: frozenset({Service.WEBAPP}),  # only the web app mints (K1)
    Secret.TOKEN_SIGNING_PUB: frozenset({Service.GATEWAY}),  # the gateway only verifies
    Secret.AGENT_API_KEY: frozenset({Service.HARNESS}),  # separate project and cap (M1 T13)
    Secret.EXTRACTOR_API_KEY: frozenset({Service.INTAKE}),
    Secret.MCP_GATEWAY_IDENTITY: frozenset({Service.GATEWAY, Service.MCP}),  # C-16
    Secret.INTAKE_CALLER_KEY: frozenset({Service.WEBAPP, Service.INTAKE}),
    Secret.RETRIEVAL_CALLER_KEY: frozenset({Service.GATEWAY, Service.RETRIEVAL}),
    Secret.PARTNER_KEYS: frozenset({Service.INTAKE}),
    Secret.STAFF_ACCOUNTS: frozenset({Service.STAFF}),
    Secret.OPSFEED_SIGNING_KEY: frozenset({Service.OPSFEED}),
    Secret.OPSFEED_SIGNING_PUB: frozenset({Service.BOOKING}),
    # K3 runs in process wherever it is called, and its send_email reaches svc-notify.
    Secret.NOTIFY_CALLER_KEY: frozenset(
        {Service.NOTIFY, Service.BOOKING, Service.GATEWAY, Service.STAFF}
    ),
    **{db_password_secret(s): frozenset({s}) for s in Service if s not in SERVICES_WITHOUT_DB},
}


def container_of(service: Service) -> Service:
    """The Compose service a logical service runs in."""
    return HOSTED_IN.get(service, service)


class Env(StrEnum):
    """Environment-variable names. Values never go in Git; see .env.example."""

    ANTHROPIC_API_KEY = "ANTHROPIC_API_KEY"
    AGENT_MODEL = "NILEAIR_AGENT_MODEL"
    EXTRACTOR_MODEL = "NILEAIR_EXTRACTOR_MODEL"
    TOKEN_PRIVATE_KEY_FILE = "NILEAIR_TOKEN_PRIVATE_KEY_FILE"
    TOKEN_PUBLIC_KEY_FILE = "NILEAIR_TOKEN_PUBLIC_KEY_FILE"
    TOKEN_TTL_SECONDS = "NILEAIR_TOKEN_TTL_SECONDS"
    POSTGRES_HOST = "POSTGRES_HOST"
    POSTGRES_PORT = "POSTGRES_PORT"
    POSTGRES_DB = "POSTGRES_DB"
    MAILPIT_SMTP_HOST = "MAILPIT_SMTP_HOST"
    MAILPIT_SMTP_PORT = "MAILPIT_SMTP_PORT"
    # Added 7 Dec 2026 (Rinal):
    SERVICE = "NILEAIR_SERVICE"  # which Service this process is; set by Compose
    SECRETS_DIR = "NILEAIR_SECRETS_DIR"  # overrides the secrets directory
    ANTHROPIC_API_KEY_FILE = "ANTHROPIC_API_KEY_FILE"  # read by the container entrypoint
    MCP_IDENTITY_FILE = "NILEAIR_MCP_IDENTITY_FILE"
    MODEL_CACHE_DIR = "NILEAIR_MODEL_CACHE_DIR"  # where load_model keeps checked models
    SANDBOX_INBOX = "NILEAIR_SANDBOX_INBOX"
    SANDBOX_OUTBOX = "NILEAIR_SANDBOX_OUTBOX"
    IN_SANDBOX = "NILEAIR_IN_SANDBOX"  # "1" only inside the parser sandbox (T-29)
    PARSER_OCR = "NILEAIR_PARSER_OCR"  # "tesseract" (default) or "off" (tests only)
    ALERT_SMTP_TO = "NILEAIR_ALERT_SMTP_TO"  # supervisors' alert inbox (Mailpit only)
    # Added 7 Dec 2026 (Khaled): which provider serves the Messages API (llm_client.settings)
    LLM_PROVIDER = "NILEAIR_LLM_PROVIDER"


SANDBOX_JOB_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class SecretMissing(RuntimeError):
    """A required secret file is absent or empty. Services must refuse to start."""


def secrets_dir() -> Path:
    """``$NILEAIR_SECRETS_DIR``, else ``/run/secrets`` if it exists, else ``./secrets``."""
    override = os.environ.get(Env.SECRETS_DIR, "").strip()
    if override:
        return Path(override)
    if Path(SECRETS_DIR).is_dir():
        return Path(SECRETS_DIR)
    return Path(LOCAL_SECRETS_DIR)


def secret_path(name: str) -> Path:
    if not name or "/" in name or "\\" in name or name.startswith("."):
        raise ValueError("secret names are plain file names")
    return secrets_dir() / name


def read_secret(name: str) -> str:
    """The secret's contents without the trailing newline. Raises ``SecretMissing``; the
    message names the secret, never its value."""
    path = secret_path(name)
    try:
        value = path.read_text(encoding="utf-8").rstrip("\r\n")
    except OSError:
        raise SecretMissing(f"secret {name!r} not found in {path.parent}") from None
    if not value:
        raise SecretMissing(f"secret {name!r} is empty")
    return value


def database_conninfo(service: Service) -> str:
    """libpq connection string for ``service``'s own role. Contains the password: pass it
    straight to the driver, never log it."""
    password = read_secret(db_password_secret(service))
    parts = {
        "host": os.environ.get(Env.POSTGRES_HOST, "localhost"),
        "port": os.environ.get(Env.POSTGRES_PORT, "5432"),
        "dbname": os.environ.get(Env.POSTGRES_DB, "nileair"),
        "user": db_role(service),
        "password": password,
    }
    return " ".join(f"{k}={_quote(v)}" for k, v in parts.items())


def _quote(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
