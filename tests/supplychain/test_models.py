"""Model checksum loader: what it accepts, what it refuses, and that it never leaves a
half-checked model behind. No network: a fake fetcher writes the snapshot."""

import hashlib

import pytest

from supplychain import models
from supplychain.models import ModelIntegrityError, load_model, verify_model_dir
from supplychain.testing import WEIGHTS, WEIGHTS_SHA, fake_fetch

REPO = "example-org/tiny-embedder"
REV = "a" * 40


def test_a_good_model_is_returned_and_then_reused_offline(tmp_path):
    fetch = fake_fetch()
    path = load_model(REPO, REV, WEIGHTS_SHA, cache_dir=tmp_path, fetch=fetch)
    assert (path / "model.safetensors").read_bytes() == WEIGHTS
    assert fetch.calls == [(REPO, REV, models.ALLOW_PATTERNS)]
    assert all(".bin" not in p for p in models.ALLOW_PATTERNS)  # pickle is never requested
    again = load_model(REPO, REV, WEIGHTS_SHA, cache_dir=tmp_path, fetch=fake_fetch())
    assert again == path


@pytest.mark.parametrize("revision", ["main", "v1.5", "a" * 39, "A" * 40])
def test_moving_or_short_revisions_are_refused(tmp_path, revision):
    with pytest.raises(ModelIntegrityError):
        load_model(REPO, revision, WEIGHTS_SHA, cache_dir=tmp_path, fetch=fake_fetch())


def test_altered_weights_are_refused_and_nothing_is_left_behind(tmp_path):
    altered = WEIGHTS[:-1] + b"\x40"
    with pytest.raises(ModelIntegrityError, match="SHA-256"):
        load_model(REPO, REV, WEIGHTS_SHA, cache_dir=tmp_path, fetch=fake_fetch(weights=altered))
    leftovers = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert leftovers == []


def test_a_pickle_file_in_the_snapshot_is_refused(tmp_path):
    fetch = fake_fetch(extra={"pytorch_model.bin": b"\x80\x04cos\nsystem\n"})
    with pytest.raises(ModelIntegrityError, match="pickle"):
        load_model(REPO, REV, WEIGHTS_SHA, cache_dir=tmp_path, fetch=fetch)


def test_a_pickle_renamed_to_safetensors_is_refused(tmp_path):
    pickle = b"\x80\x04\x95" + b"\x00" * 64
    sha = hashlib.sha256(pickle).hexdigest()
    with pytest.raises(ModelIntegrityError, match="not safetensors"):
        load_model(REPO, REV, sha, cache_dir=tmp_path, fetch=fake_fetch(weights=pickle))


def test_a_cached_copy_tampered_after_download_is_refused(tmp_path):
    path = load_model(REPO, REV, WEIGHTS_SHA, cache_dir=tmp_path, fetch=fake_fetch())
    (path / "model.safetensors").write_bytes(WEIGHTS + b"\x00")
    with pytest.raises(ModelIntegrityError):
        load_model(REPO, REV, WEIGHTS_SHA, cache_dir=tmp_path, fetch=fake_fetch())


def test_pinned_models_also_check_tokenizer_and_config(tmp_path):
    pin = models.EMBEDDER
    (tmp_path / "model.safetensors").write_bytes(WEIGHTS)
    pinned = {"tokenizer.json": hashlib.sha256(b"real").hexdigest()}
    (tmp_path / "tokenizer.json").write_bytes(b"swapped")
    with pytest.raises(ModelIntegrityError, match="tokenizer.json"):
        verify_model_dir(tmp_path, WEIGHTS_SHA, pinned)
    (tmp_path / "tokenizer.json").write_bytes(b"real")
    verify_model_dir(tmp_path, WEIGHTS_SHA, pinned)
    (tmp_path / "added.json").write_text("{}")
    with pytest.raises(ModelIntegrityError, match="unpinned"):
        verify_model_dir(tmp_path, WEIGHTS_SHA, pinned)
    # and the real pin refuses a caller who passes a different weights hash for it
    with pytest.raises(ModelIntegrityError, match="pinned value"):
        load_model(pin.repo_id, pin.revision, "0" * 64, cache_dir=tmp_path, fetch=fake_fetch())


def test_the_embedder_pin_is_complete():
    pin = models.EMBEDDER
    assert models._REVISION.match(pin.revision)
    assert models._SHA256.match(pin.sha256)
    assert all(models._SHA256.match(v) for v in pin.files.values())
    assert not any(k.endswith(tuple(models.PICKLE_SUFFIXES)) for k in pin.files)
