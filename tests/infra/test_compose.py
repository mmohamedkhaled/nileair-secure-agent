"""infra/compose.yaml and the DB init script hold the K8 and platform controls (C-29, C-38,
C-16, C-20). These tests read the files; they need no Docker."""

import re
from pathlib import Path

import pytest
import yaml

from contracts import runtime as k8
from contracts.runtime import Service

INFRA = Path(__file__).resolve().parents[2] / "infra"
COMPOSE = yaml.safe_load((INFRA / "compose.yaml").read_text())
SERVICES = COMPOSE["services"]
INIT = (INFRA / "postgres" / "init" / "10-roles.sh").read_text()
NOT_OURS = {"postgres", "mailpit", "proxy", "ops-proxy"}  # third-party images with their own users


def _secret_names(svc):
    return {s if isinstance(s, str) else s["source"] for s in svc.get("secrets", [])}


def test_every_k8_service_container_exists():
    for s in Service:
        name = "parser-sandbox" if s is Service.PARSER_SANDBOX else k8.container_of(s).value
        assert name in SERVICES, name


def test_secrets_are_mounted_exactly_where_k8_says(record_property):
    expected: dict[str, set[str]] = {}
    for secret, who in k8.SECRET_MOUNTS.items():
        for s in who:
            expected.setdefault(k8.container_of(s).value, set()).add(str(secret))
    for name, svc in SERVICES.items():
        if name == "postgres" or name in JOBS:
            continue  # postgres sets every role's password once; the jobs are checked below
        assert _secret_names(svc) == expected.get(name, set()), name
    record_property("controls", "C-38")


# One-shot jobs (Postgres branch, 8 Dec 2026): the only holders of these two secrets.
JOBS = {"db-migrate": {"postgres_superuser_password"}, "policy-ingest": {"db_ci_pipeline"}}


def test_each_one_shot_job_holds_one_secret_runs_once_and_stays_internal():
    """The superuser password reaches the migration job only; the policy index's writer
    (ci_pipeline, C-19) the ingest job only. Neither runs again or reaches the internet."""
    internal = {n for n, v in COMPOSE["networks"].items() if (v or {}).get("internal")}
    for name, secrets in JOBS.items():
        job = SERVICES[name]
        assert _secret_names(job) == secrets, name
        assert job["restart"] == "no" and set(job["networks"]) <= internal, name
    holders = {n for n, svc in SERVICES.items() if "postgres_superuser_password" in
               _secret_names(svc)}  # fmt: skip
    assert holders == {"postgres", "db-migrate"}


def test_the_ops_feed_sends_its_scenario_once_and_stays_down():
    """python -m opsfeed.main sends one scenario and exits 0. Restarted unless-stopped, it
    replayed the NA417 cancellation every few seconds until C-21's hourly cap held them
    all for staff. It retries only while svc-booking is not yet listening."""
    assert SERVICES["svc-opsfeed"]["restart"].startswith("on-failure")


def test_postgres_holds_only_database_passwords():
    assert all(n.startswith(("db_", "postgres_")) for n in _secret_names(SERVICES["postgres"]))


def test_parser_sandbox_is_isolated():
    sb = SERVICES["parser-sandbox"]
    assert sb["network_mode"] == "none"
    assert "networks" not in sb and "ports" not in sb
    assert sb["read_only"] is True
    assert sb["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in sb["security_opt"]
    assert sb["mem_limit"] and sb["cpus"] and sb["pids_limit"]
    assert not _secret_names(sb)
    assert not any("POSTGRES" in k for k in sb.get("environment", {}))
    assert "sandbox_inbox:/inbox:ro" in sb["volumes"]


@pytest.mark.parametrize("name", sorted(set(SERVICES) - NOT_OURS))
def test_our_services_are_hardened(name):
    svc = SERVICES[name]
    assert svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in svc["security_opt"]
    assert svc["user"] == "10001:10001"
    assert svc["mem_limit"] and svc["pids_limit"]
    assert not svc.get("privileged")


def test_published_ports():
    published = {n: s["ports"] for n, s in SERVICES.items() if s.get("ports")}
    assert published == {
        "proxy": ["8080:8080"],
        "ops-proxy": ["127.0.0.1:8081:8081", "127.0.0.1:8025:8025"],
    }


def test_every_published_port_is_on_a_network_docker_publishes():
    """Docker publishes nothing for a container whose networks are all internal: svc-staff
    (8081) and Mailpit (8025) listed ports but answered nobody (found 8 Dec 2026)."""
    internal = {n for n, v in COMPOSE["networks"].items() if (v or {}).get("internal")}
    for name, svc in SERVICES.items():
        if svc.get("ports"):
            assert _networks(svc) - internal, name


def test_the_staff_and_mail_ui_forwarder_holds_nothing_and_reaches_only_them():
    """ops-proxy publishes the two this-machine-only ports. It holds no secret and shares
    one internal network with svc-staff and one with Mailpit, so neither of those two
    reaches the internet itself (M1 Section 2)."""
    ops = SERVICES["ops-proxy"]
    assert not ops.get("secrets") and not ops.get("profiles")
    members = {net: {n for n, s in SERVICES.items() if net in _networks(s)}
               for net in ("staff_ui", "mail_ui")}  # fmt: skip
    assert members == {"staff_ui": {"svc-staff", "ops-proxy"},
                       "mail_ui": {"mailpit", "ops-proxy"}}  # fmt: skip
    assert COMPOSE["networks"]["staff_ui"]["internal"] is True
    assert COMPOSE["networks"]["mail_ui"]["internal"] is True


def test_only_the_gateway_shares_a_network_with_mcp():
    on_mcp = {n for n, s in SERVICES.items() if "mcp" in _networks(s)}
    assert on_mcp == {"svc-gateway", "svc-mcp"}
    assert COMPOSE["networks"]["mcp"]["internal"] is True


def _networks(svc):
    nets = svc.get("networks", [])
    return set(nets if isinstance(nets, list) else nets)


def test_partners_reach_intake_through_a_network_only_the_proxy_shares():
    """RG-34: nginx forwards exactly /v1/partner-uploads to svc-intake. Intake is not on edge,
    the network that carries the public port; it shares one internal network with the
    proxy and no one else (team review of 8 Dec)."""
    assert "edge" not in _networks(SERVICES["svc-intake"])
    on_partner = {n for n, s in SERVICES.items() if "partner" in _networks(s)}
    assert on_partner == {"proxy", "svc-intake"}
    assert COMPOSE["networks"]["partner"]["internal"] is True
    on_edge = {n for n, s in SERVICES.items() if "edge" in _networks(s)}
    assert on_edge == {"proxy", "svc-webapp"}


def test_only_webapp_intake_and_the_model_fetch_job_reach_the_internet():
    internal = {n for n, v in COMPOSE["networks"].items() if (v or {}).get("internal")}
    outside = {n for n, s in SERVICES.items() if _networks(s) - internal}
    assert outside == {"proxy", "ops-proxy", "svc-webapp", "svc-intake", "model-fetch"}


def test_the_model_fetch_job_holds_nothing_and_is_the_only_writer_of_the_model_cache():
    """RG-33: the one container that downloads the model reaches only the internet, holds no
    secret and no database network, runs once, and runs the checksum loader (C-20)."""
    job = SERVICES["model-fetch"]
    assert job["restart"] == "no" and not _secret_names(job)
    assert _networks(job) == {"egress"}
    assert job["command"] == ["python", "-m", "supplychain.models"]
    writers = {n for n, svc in SERVICES.items() for v in svc.get("volumes", [])
               if v.split(":")[0] == "models" and not v.split(":")[2:3] == ["ro"]}  # fmt: skip
    assert writers == {"model-fetch"}
    for name in ("svc-retrieval", "svc-intake", "policy-ingest"):  # all embed with one model
        svc = SERVICES[name]
        assert svc["build"]["args"]["REQUIREMENTS"] == "embeddings", name
        assert svc["depends_on"]["model-fetch"]["condition"] == "service_completed_successfully"


def test_webapp_runs_one_worker_and_trusts_only_the_proxy():
    cmd = SERVICES["svc-webapp"]["command"]
    assert cmd[cmd.index("--workers") + 1] == "1"  # RQ-28
    proxy_ip = SERVICES["proxy"]["networks"]["edge"]["ipv4_address"]
    assert cmd[cmd.index("--forwarded-allow-ips") + 1] == proxy_ip  # RQ-24


def test_db_roles_match_k8():
    roles = set(re.search(r"ROLES=\(([^)]*)\)", INIT).group(1).split())
    expected = {k8.db_role(s) for s in Service if s not in k8.SERVICES_WITHOUT_DB}
    assert roles == expected | {k8.CI_DB_ROLE}
    assert "svc_parser_sandbox" not in INIT  # C-29: no role at all


def test_audit_log_is_insert_only():
    assert "GRANT INSERT, SELECT ON d6_audit.events TO svc_gateway;" in INIT
    assert re.search(r"BEFORE UPDATE OR DELETE ON d6_audit\.events", INIT)
    assert re.search(r"BEFORE TRUNCATE ON d6_audit\.events", INIT)
    assert not re.search(r"GRANT[^;]*(UPDATE|DELETE)[^;]*d6_audit", INIT)


def test_only_ci_writes_the_policy_index():
    writers = re.findall(r"grant_rw\('d4_policy',\s*'(\w+)'\)", INIT)
    assert writers == [k8.CI_DB_ROLE]


def test_every_named_volume_a_service_writes_starts_owned_by_the_service_user():
    """A named volume copies its owner from the image's folder on first use; a folder the
    image lacks starts as root's, and uid 10001 cannot write it. /events was missing, so
    intake's hidden-text flags never reached svc-alerts (found 8 Dec 2026)."""
    dockerfile = (INFRA / "docker" / "Dockerfile.service").read_text()
    chowned = set()
    for line in re.findall(r"chown 10001:10001 ([^\n&]+)", dockerfile):
        chowned |= set(line.split())
    named = set(COMPOSE.get("volumes", {}))
    for name, svc in SERVICES.items():
        if name in NOT_OURS:
            continue
        for v in svc.get("volumes", []):
            source, target, *mode = v.split(":")
            if source in named and mode != ["ro"]:
                assert target in chowned, (name, target)
