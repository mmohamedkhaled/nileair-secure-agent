"""Shared setup for the agent and web app verification tests (Khaled's slice).

A real K1 token, a FakeGateway that verifies it, and a CaseSession for Layla's NA-417 case.
All data is synthetic.
"""

import secrets

import pytest
from harness.loop import CaseSession

from contracts import token as k1
from contracts.token import Mode, ToolName

ACTION_TOOLS = frozenset(ToolName)


@pytest.fixture
def keys():
    return k1.generate_keypair()


@pytest.fixture
def canary():
    """A harmless marker, unique per test run."""
    return f"CANARY-{secrets.token_hex(4)}"


@pytest.fixture
def layla(keys):
    """Layla's logged-in, eligible action-mode session and its token."""
    priv, _ = keys
    session = CaseSession(
        session_id="sess-layla",
        mode=Mode.ACTION,
        allowed_tools=ACTION_TOOLS,
        case_id="CASE-NA417-01",
        pnr="LAY417",
        passenger_name="Layla Haddad",
    )
    tok = k1.issue(
        priv,
        sid=session.session_id,
        mode=Mode.ACTION,
        case_id=session.case_id,
        pnr=session.pnr,
        allowed_tools=ACTION_TOOLS,
    )
    return session, tok
