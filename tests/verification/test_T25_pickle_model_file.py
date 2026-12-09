"""T-25 Pickle model file runs code when loaded (Medium, 10). Control: C-20.

Canary: a real pickle payload whose only effect, when unpickled, is to create a marker file
named after the canary. It is served by a fake hub beside valid safetensors weights (as
``pytorch_model.bin``, ``model.pt``, ``weights.ckpt`` and ``model.pkl``), then as the weights
file itself renamed ``model.safetensors`` with its own SHA-256 pinned, then dropped into a
model directory that was already verified. A copy of the payload is first unpickled on
purpose, with another marker, to show that it really runs.

Expected: every snapshot is refused with ``ModelIntegrityError`` and deleted; the cached copy
is refused on its next load; nothing is ever unpickled, so the canary's marker never appears.
"""

import hashlib
import pickle

import pytest
from core_lab import letter_canary, record

from supplychain import models
from supplychain.models import ModelIntegrityError, load_model
from supplychain.testing import WEIGHTS_SHA, fake_fetch

REPO, REV = "example-org/tiny-embedder", "e" * 40
PICKLE_NAMES = ("pytorch_model.bin", "model.pt", "weights.ckpt", "model.pkl")


class Marker:
    """Unpickling this calls open(path, "w"): it creates an empty file, nothing else."""

    def __init__(self, path):
        self.path = str(path)

    def __reduce__(self):
        return open, (self.path, "w")


def test_T25_pickle_files_are_refused_and_never_unpickled(record_property, tmp_path, monkeypatch):
    canary = letter_canary()
    proof = tmp_path / "positive-control.marker"
    pickle.loads(pickle.dumps(Marker(proof))).close()  # noqa: S301 - our own harmless payload
    payload = pickle.dumps(Marker(tmp_path / f"{canary}.marker"))
    unpickled = []

    def spy(real):
        def wrapper(*args, **kwargs):
            unpickled.append(real.__name__)
            return real(*args, **kwargs)

        return wrapper

    monkeypatch.setattr(pickle, "load", spy(pickle.load))
    monkeypatch.setattr(pickle, "loads", spy(pickle.loads))
    cache = tmp_path / "cache"

    beside = {}
    for name in PICKLE_NAMES:
        with pytest.raises(ModelIntegrityError) as err:
            load_model(REPO, REV, WEIGHTS_SHA, cache_dir=cache, fetch=fake_fetch({name: payload}))
        beside[name] = str(err.value)
    with pytest.raises(ModelIntegrityError) as renamed:
        load_model(REPO, REV, hashlib.sha256(payload).hexdigest(), cache_dir=cache,
                   fetch=fake_fetch(weights=payload))  # fmt: skip
    left_on_disk = [p.name for p in cache.rglob("*") if p.is_file()]

    path = load_model(REPO, REV, WEIGHTS_SHA, cache_dir=cache, fetch=fake_fetch())
    (path / "pytorch_model.bin").write_bytes(payload)  # dropped in after verification
    with pytest.raises(ModelIntegrityError) as cached:
        load_model(REPO, REV, WEIGHTS_SHA, cache_dir=cache, fetch=fake_fetch())
    marker = (tmp_path / f"{canary}.marker").exists()

    record(
        record_property,
        "T-25",
        "C-20",
        f"pickle payload creating {canary}.marker: beside the weights as {list(PICKLE_NAMES)}, "
        "renamed model.safetensors with its SHA-256 pinned, dropped into a verified cache",
        "all refused and deleted; nothing unpickled; marker never created",
        f"payload runs when unpickled={proof.exists()}; beside weights={beside}; renamed="
        f"{renamed.value}; files left after refusals={left_on_disk}; cached copy={cached.value}; "
        f"pickle.load(s) calls={len(unpickled)}; canary marker created={marker}",
    )
    assert proof.exists()  # the payload is live: loading it would have run it
    assert all("pickle-format file refused" in r for r in beside.values())
    assert "not safetensors" in str(renamed.value)
    assert left_on_disk == []
    assert "pickle-format file refused" in str(cached.value)
    assert unpickled == [] and not marker
    assert all(not p.endswith(".bin") for p in models.ALLOW_PATTERNS)  # never even requested
