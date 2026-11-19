"""K8 - Runtime conventions. Provider: Rinal. Consumers: everyone.

Status: DRAFT - Rinal to confirm by Fri 20 Nov 2026.

Service names double as Compose service names, database roles (one per service) and
secret-file prefixes. Keep this file the single source of truth.
"""

from __future__ import annotations

from enum import StrEnum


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


def db_role(service: Service) -> str:
    """Postgres role for a service, e.g. svc-booking -> svc_booking."""
    return service.value.replace("-", "_")


SECRETS_DIR = "/run/secrets"  # Docker secrets mount; local runs use ./secrets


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
