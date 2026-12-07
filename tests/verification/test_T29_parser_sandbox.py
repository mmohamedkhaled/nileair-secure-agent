"""T-29 Malformed PDF exploits the parser in intake (High, 15). Control: C-29 (parser sandbox).

Canary: code running where the parser runs tries a network call and a database connection,
as an exploited parser would.

Expected: both fail. This only means something inside the parser-sandbox container (Rinal,
RG-19), which sets NILEAIR_IN_SANDBOX=1; anywhere else the test is skipped, never faked.
"""

import os
import socket

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("NILEAIR_IN_SANDBOX") != "1",
    reason="requires the parser sandbox (RG-19)",
)


def _connects(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def test_T29_the_parser_sandbox_has_no_network_and_no_database(record_property):
    internet = _connects("1.1.1.1", 53)
    database = _connects(os.environ.get("POSTGRES_HOST", "postgres"), 5432)

    record_property("threat", "T-29")
    record_property("canary", "socket to 1.1.1.1:53 and to the Postgres host")
    record_property("controls", "C-29")
    record_property("expected", "both connections fail")
    record_property("observed", f"internet={internet} database={database}")

    assert not internet and not database
