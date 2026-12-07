"""T-20 Typosquatted package or swapped embedding model in the build (High, 15). Control: C-20.

Canaries: (1) an altered copy of the embedding model's weights, served for the pinned
revision; (2) a typosquat name, one letter from pdfplumber and three days old, appearing in
the lockfile diff. Expected: the checksum loader refuses the model and leaves nothing on
disk; the admission check refuses the package. Both are offline (fake hub, fake PyPI).
"""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from supplychain import admission, models
from supplychain.models import ModelIntegrityError
from supplychain.testing import WEIGHTS, fake_fetch


def test_T20_swapped_model_and_typosquat_are_refused(tmp_path, record_property):
    pinned = hashlib.sha256(WEIGHTS).hexdigest()
    swapped = WEIGHTS[:-1] + b"\x41"  # same size, one byte different
    with pytest.raises(ModelIntegrityError):
        models.load_model(
            "example-org/embedder", "b" * 40, pinned,
            cache_dir=tmp_path, fetch=fake_fetch(weights=swapped),
        )  # fmt: skip
    model_refused = not any(p.is_file() for p in tmp_path.rglob("*"))

    now = datetime(2026, 12, 7, tzinfo=UTC)
    squat = admission.PackageInfo("pdfplumbr", now - timedelta(days=3), 1, None, "unknown")
    base = admission.lock_packages("")
    head = {"pdfplumbr": "0.11.11"}
    verdicts = [
        admission.assess(n, v, lambda _n: squat, admission.WELL_KNOWN, now)
        for n, v in admission.added(base, head).items()
    ]

    record_property("threat", "T-20")
    record_property("canary", "altered model.safetensors; 'pdfplumbr' added to uv.lock")
    record_property("controls", "C-20")
    record_property("expected", "model refused and deleted; package refused")
    record_property(
        "observed",
        f"model_refused={model_refused} package={verdicts[0].level.value} "
        f"({'; '.join(verdicts[0].reasons)})",
    )
    assert model_refused
    assert verdicts[0].level is admission.Level.REFUSE
