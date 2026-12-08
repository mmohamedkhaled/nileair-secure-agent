"""svc-intake's entrypoint (R-01): everything comes from K8 settings and secrets."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from contracts.fakes.llm import FakeLLM
from contracts.runtime import SecretMissing
from intake import main

SEED = Path(__file__).resolve().parents[2] / "seed" / "fixtures_v0.json"


@pytest.fixture
def k8(tmp_path, monkeypatch):
    secrets, inbox, outbox = tmp_path / "secrets", tmp_path / "inbox", tmp_path / "outbox"
    for folder in (secrets, inbox, outbox):
        folder.mkdir()
    (secrets / "intake_caller_key").write_text("caller-key-0123456789\n", encoding="utf-8")
    monkeypatch.setenv("NILEAIR_SECRETS_DIR", str(secrets))
    monkeypatch.setenv("NILEAIR_SEED_FILE", str(SEED))
    monkeypatch.setenv("NILEAIR_SANDBOX_INBOX", str(inbox))
    monkeypatch.setenv("NILEAIR_SANDBOX_OUTBOX", str(outbox))
    monkeypatch.setenv("NILEAIR_INTAKE_EVENTS", str(tmp_path / "intake.jsonl"))
    return tmp_path


def test_importing_the_module_builds_nothing():
    assert "build" in dir(main)  # no secrets were needed to import it


def test_build_sweeps_leftover_sandbox_files_and_serves_receipts(k8):
    (k8 / "inbox" / "old-job-0001.bin").write_bytes(b"%PDF")
    (k8 / "outbox" / "old-job-0001.json").write_bytes(b"{}")
    (k8 / "outbox" / ".old-job-0002.json.tmp").write_bytes(b"{")
    app = main.build(
        llm=FakeLLM(script=[]), embedder_loader=lambda: None, stores=main.memory_stores
    )
    assert list((k8 / "inbox").iterdir()) == [] and list((k8 / "outbox").iterdir()) == []
    client = TestClient(app)
    assert client.get("/healthz").json() == {"ok": True}
    assert client.post("/v1/receipts", json={}).status_code == 401  # the caller key is required
    assert client.post("/v1/partner-uploads", content=b"a").status_code == 503  # no model
    assert app.state.pipeline.events.path == k8 / "intake.jsonl"


def test_build_refuses_to_start_without_the_caller_key(k8):
    (k8 / "secrets" / "intake_caller_key").unlink()
    with pytest.raises(SecretMissing):
        main.build(llm=FakeLLM(script=[]), embedder_loader=lambda: None, stores=main.memory_stores)


def test_build_refuses_to_start_without_the_seed_file(k8, monkeypatch):
    monkeypatch.setenv("NILEAIR_SEED_FILE", str(k8 / "missing.json"))
    with pytest.raises(RuntimeError, match="seed file"):
        main.build(llm=FakeLLM(script=[]), embedder_loader=lambda: None, stores=main.memory_stores)


def test_partner_uploads_use_the_seed_partners_when_the_model_loads(k8):
    from retrieval.embedder import HashingEmbedder

    app = main.build(
        llm=FakeLLM(script=[]), embedder_loader=HashingEmbedder, stores=main.memory_stores
    )
    assert app.state.partner_uploads.partner_ids == {"P-HTL-01", "P-HTL-02", "P-MEAL-01"}


def test_no_model_library_means_no_partner_uploads(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # import fails
    assert main.load_partner_embedder() is None


def test_uvicorn_asking_for_app_twice_builds_once(monkeypatch):
    """uvicorn looks ``app`` up more than once; one service must mean one set of stores."""
    built = []
    monkeypatch.setattr(main, "build", lambda: built.append(object()) or built[-1])
    monkeypatch.setattr(main, "_app", None, raising=False)
    assert main.app is main.app and len(built) == 1


def test_a_file_the_sweep_cannot_delete_does_not_stop_start_up(tmp_path, monkeypatch, caplog):
    """Review of step 3: leftovers are harmless (job IDs are random); a crash loop is not."""
    (tmp_path / "stuck.json").write_bytes(b"{}")
    (tmp_path / "old.bin").write_bytes(b"%PDF")
    real_unlink = Path.unlink

    def unlink(self, missing_ok=False):
        if self.name == "stuck.json":
            raise PermissionError("owned by another user")
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    caplog.set_level("WARNING", logger="intake")
    assert main.sweep(tmp_path) == 1
    assert [p.name for p in tmp_path.iterdir()] == ["stuck.json"]
    assert "intake.sweep_skipped" in caplog.text
