"""The partner upload endpoint: key auth, failed-auth limit, size and type checks."""

import pytest
from fastapi.testclient import TestClient
from seed.documents import clean_rate_sheet_csv

from intake.api import create_partner_app
from intake.partners import PartnerKeyStore, PartnerUploads
from intake.runner import InProcessRunner
from retrieval.embedder import HashingEmbedder
from retrieval.index import InMemoryVectorIndex

URL = "/v1/partner-uploads"


class Clock:
    now = 1_800_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def api():
    keys = PartnerKeyStore()
    key = keys.issue("P-HTL-01")
    index = InMemoryVectorIndex()
    uploads = PartnerUploads(runner=InProcessRunner(), embedder=HashingEmbedder(), index=index,
                             partner_ids={"P-HTL-01"})  # fmt: skip
    clock = Clock()
    client = TestClient(create_partner_app(uploads=uploads, keys=keys, clock=clock))
    return client, key, index, clock


def post(client, body, key=None, ctype="text/csv"):
    headers = {"Content-Type": ctype}
    if key is not None:
        headers["Authorization"] = f"Bearer {key}"
    return client.post(URL, content=body, headers=headers)


def test_a_good_key_and_csv_is_accepted(api):
    client, key, index, _ = api
    r = post(client, clean_rate_sheet_csv("Lotus Transit Hotel"), key)
    assert r.status_code == 200 and r.json()["accepted"] is True and r.json()["chunks"] >= 1
    assert index.count_owner("P-HTL-01") >= 1
    assert (
        r.headers["X-Content-Type-Options"] == "nosniff"
        and r.headers["Cache-Control"] == "no-store"
    )
    assert key not in r.text


def test_missing_or_wrong_key_is_401_with_no_hint(api):
    client, key, index, _ = api
    for bad in (None, "", "wrong", key + "x"):
        r = post(client, b"a,b\nc,d\n", bad)
        assert r.status_code == 401 and r.json() == {"error": "unauthorized"}
    assert index.count_owner("P-HTL-01") == 0


def test_ten_failures_lock_out_wrong_keys_but_never_a_valid_one(api):
    """Khalil's review of #4: behind the proxy many partners share one address, so a script
    sending wrong keys must not lock the real partners out (the flaw fixed in DD-95)."""
    client, key, _, clock = api
    for _ in range(10):
        assert post(client, b"a,b\nc,d\n", "wrong").status_code == 401
    assert post(client, b"a,b\nc,d\n", "wrong").status_code == 429
    assert post(client, clean_rate_sheet_csv("Lotus"), key).status_code == 200  # same address
    assert post(client, b"a,b\nc,d\n", "wrong").status_code == 429  # still locked for guesses
    clock.now += 601
    assert post(client, b"a,b\nc,d\n", "wrong").status_code == 401


def test_a_valid_key_for_a_partner_not_in_the_seed_is_403_and_nothing_is_indexed():
    """RQ-32(a), found by the TB-17 boundary test: a key that still names a partner the seed no
    longer lists (a delisted hotel) made upload() raise, so the endpoint answered 500. It is now
    403 before the body is read. It is not a guess, so it does not count toward the lockout."""
    keys = PartnerKeyStore()
    key, delisted = keys.issue("P-HTL-01"), keys.issue("P-HTL-99")
    index = InMemoryVectorIndex()
    uploads = PartnerUploads(runner=InProcessRunner(), embedder=HashingEmbedder(), index=index,
                             partner_ids={"P-HTL-01"})  # fmt: skip
    client = TestClient(create_partner_app(uploads=uploads, keys=keys, clock=Clock()))
    for _ in range(11):
        r = post(client, clean_rate_sheet_csv("Delisted Hotel"), delisted)
        assert r.status_code == 403 and r.json() == {"error": "forbidden"}
    assert index.count_owner("P-HTL-99") == 0
    assert post(client, b"a,b\nc,d\n", "wrong").status_code == 401  # not locked out
    assert post(client, clean_rate_sheet_csv("Lotus"), key).status_code == 200


def test_size_and_type_checks(api):
    client, key, _, _ = api
    assert post(client, b"a" * (2 * 1024 * 1024 + 1), key).status_code == 413
    assert post(client, b"\x89PNG\r\n\x1a\n", key, ctype="image/png").status_code == 415
    r = post(client, b"\xff\xfe", key)
    assert r.status_code == 422 and r.json() == {"accepted": False, "reason": "unreadable"}


def test_no_api_explorer(api):
    client, *_ = api
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404
