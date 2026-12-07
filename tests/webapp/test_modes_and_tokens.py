"""C-13 modes set by code, and C-30 token minting: bound, scoped, never shown or logged."""

import uuid

import pytest

from contracts import token as k1
from contracts.core_services import Eligibility
from contracts.token import Mode, ToolName
from webapp.bookings import BookingContact
from webapp.eligibility import CoreServicesEligibility
from webapp.sessions import SESSION_COOKIE, Session
from webapp.tokens import TokenMinter

OMAR = BookingContact("omar.saleh@example.invalid", "Omar Saleh")  # as in conftest


def session_of(web):
    return web.sessions.get(web.client.cookies.get(SESSION_COOKIE))


def test_an_eligible_booking_gets_an_action_token_bound_to_session_and_case(web):
    web.login()
    session = session_of(web)
    claims = k1.verify(web.public_key, session.token)
    assert session.mode is Mode.ACTION and not session.guest
    assert claims.mode is Mode.ACTION
    assert claims.sid == session.session_id
    assert (claims.case_id, claims.pnr) == ("CASE-NA417-01", "LAY417")
    assert claims.allowed_tools == frozenset(ToolName)  # includes handoff_to_human
    assert claims.exp - claims.iat == 30 * 60
    assert session.passenger_name == "Layla Haddad"


def test_a_booking_that_is_not_eligible_gets_q_and_a_only(web):
    web.login(pnr="OMR123", contact=OMAR)
    session = session_of(web)
    claims = k1.verify(web.public_key, session.token)
    assert session.mode is Mode.QA and claims.mode is Mode.QA
    assert claims.allowed_tools == frozenset({ToolName.SEARCH_POLICY})
    assert claims.case_id is None and claims.pnr is None


def test_the_token_never_reaches_the_browser(web):
    login = web.login()
    token = session_of(web).token
    for response in (login, web.client.get("/chat"), web.client.get("/login")):
        for part in (token, *token.split(".")):
            assert part not in response.text
            assert all(part not in value for value in response.headers.values())


def test_session_repr_hides_the_token_and_name():
    marker = f"marker-{uuid.uuid4().hex}"
    session = Session("sid", Mode.ACTION, 0.0, False, token=marker, passenger_name="X Y")
    assert marker not in repr(session) and "X Y" not in repr(session)


def test_the_harness_view_carries_mode_case_and_redaction_values(web):
    web.login()
    view = session_of(web).for_harness()
    assert (view.mode, view.case_id, view.pnr, view.passenger_name) == (
        Mode.ACTION,
        "CASE-NA417-01",
        "LAY417",
        "Layla Haddad",
    )
    assert ToolName.HANDOFF_TO_HUMAN in view.allowed_tools


class BrokenCore:
    def check_eligibility(self, pnr):
        raise ConnectionError("K3 down")


class CaselessCore:
    def check_eligibility(self, pnr):
        return Eligibility(eligible=True, case_id=None, reason="odd")


@pytest.mark.parametrize("core", [BrokenCore(), CaselessCore()], ids=["k3-down", "no-case"])
def test_eligibility_fails_closed(core):
    assert CoreServicesEligibility(core).check("LAY417").eligible is False


def test_the_minter_needs_its_key_file(monkeypatch):
    monkeypatch.delenv("NILEAIR_TOKEN_PRIVATE_KEY_FILE", raising=False)
    with pytest.raises(RuntimeError, match="NILEAIR_TOKEN_PRIVATE_KEY_FILE"):
        TokenMinter.from_env()


def test_the_minter_loads_its_key_from_the_k8_path(monkeypatch, tmp_path):
    k1._keygen(str(tmp_path))
    monkeypatch.setenv("NILEAIR_TOKEN_PRIVATE_KEY_FILE", str(tmp_path / "token_signing.key"))
    minter = TokenMinter.from_env()
    tok = minter.mint(session_id="s", mode=Mode.QA)
    assert k1.verify(k1.load_public_key(tmp_path / "token_signing.pub"), tok).mode is Mode.QA
    assert repr(minter) == "TokenMinter(<key hidden>)"


def test_q_and_a_tokens_never_carry_a_case_even_if_one_is_passed():
    priv, pub = k1.generate_keypair()
    tok = TokenMinter(priv).mint(session_id="s", mode=Mode.QA, case_id="C-1", pnr="LAY417")
    claims = k1.verify(pub, tok)
    assert claims.case_id is None and claims.pnr is None
