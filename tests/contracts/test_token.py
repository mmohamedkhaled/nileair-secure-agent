"""K1 capability token: signature, expiry and mode rules."""

import pytest

from contracts import token as k1
from contracts.token import Mode, ToolName

NOW = 1_800_000_000


@pytest.fixture
def keys():
    return k1.generate_keypair()


def _action_token(priv, **kw):
    return k1.issue(
        priv,
        sid="s1",
        mode=Mode.ACTION,
        case_id="C-1",
        pnr="LAY417",
        allowed_tools={ToolName.GET_BOOKING, ToolName.ISSUE_VOUCHER},
        now=NOW,
        **kw,
    )


def test_round_trip(keys):
    priv, pub = keys
    claims = k1.verify(pub, _action_token(priv), now=NOW + 10)
    assert claims.mode is Mode.ACTION
    assert claims.pnr == "LAY417"
    assert ToolName.ISSUE_VOUCHER in claims.allowed_tools
    assert claims.exp == NOW + k1.DEFAULT_TTL_SECONDS


def test_unique_jti(keys):
    priv, pub = keys
    a = k1.verify(pub, _action_token(priv), now=NOW)
    b = k1.verify(pub, _action_token(priv), now=NOW)
    assert a.jti != b.jti


def test_expired(keys):
    priv, pub = keys
    with pytest.raises(k1.TokenError, match="expired"):
        k1.verify(pub, _action_token(priv), now=NOW + k1.DEFAULT_TTL_SECONDS)


def test_wrong_key(keys):
    priv, _ = keys
    _, other_pub = k1.generate_keypair()
    with pytest.raises(k1.TokenError, match="signature"):
        k1.verify(other_pub, _action_token(priv), now=NOW)


def test_tampered_claims_rejected(keys):
    """Widening allowed_tools in the payload must break the signature."""
    priv, pub = keys
    body, sig = _action_token(priv).split(".")
    raw = k1._b64d(body).replace(b'"get_booking"', b'"send_email"')
    with pytest.raises(k1.TokenError, match="signature"):
        k1.verify(pub, f"{k1._b64e(raw)}.{sig}", now=NOW)


@pytest.mark.parametrize("bad", ["", "abc", "a.b.c", "!!!.???", "x" * 5000])
def test_malformed(keys, bad):
    _, pub = keys
    with pytest.raises(k1.TokenError):
        k1.verify(pub, bad, now=NOW)


def test_qa_token_only_search_policy(keys):
    priv, _ = keys
    with pytest.raises(ValueError):
        k1.issue(priv, sid="g", mode=Mode.QA, allowed_tools={ToolName.ISSUE_VOUCHER}, now=NOW)
    k1.issue(priv, sid="g", mode=Mode.QA, allowed_tools={ToolName.SEARCH_POLICY}, now=NOW)


def test_action_token_needs_case_and_pnr(keys):
    priv, _ = keys
    with pytest.raises(ValueError):
        k1.issue(priv, sid="s", mode=Mode.ACTION, allowed_tools=set(), now=NOW)


@pytest.mark.parametrize("junk", ["!!", "\n", "==", " "])
def test_a_token_has_exactly_one_string_form(keys, junk):
    """DD-105: characters outside the alphabet are rejected, not silently dropped."""
    priv, pub = keys
    tok = _action_token(priv)
    claims, signature = tok.split(".")
    altered = f"{claims[:10]}{junk}{claims[10:]}.{signature}"
    with pytest.raises(k1.TokenError):
        k1.verify(pub, altered, now=NOW)
    assert k1.verify(pub, tok, now=NOW).sid == "s1"
