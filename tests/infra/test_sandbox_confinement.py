"""The parser child's Landlock confinement (C-29, RG-35). Owner: Rinal.

Canary: a stand-in for an exploited parser, run by the real worker inside the sandbox image,
tries to forge another job's answer in the outbox and to read another passenger's upload
from the inbox. Expected: both are refused; the child can still write its own temporary
folder and answer on stdout. Runs only in the parser-sandbox image (NILEAIR_IN_SANDBOX=1),
where CI runs it next to T-29; elsewhere it is skipped, never faked.
"""

import json
import os
from pathlib import Path

import pytest

from intake.testing import load_worker

pytestmark = pytest.mark.skipif(
    os.environ.get("NILEAIR_IN_SANDBOX") != "1",
    reason="requires the parser sandbox (RG-19)",
)

IMAGE_WORKER = Path("/app/worker.py")
REPO_WORKER = Path(__file__).resolve().parents[2] / "infra" / "sandbox" / "worker.py"

HOSTILE = """
import json, os, sys
def tried(action):
    try:
        action()
        return "done"
    except OSError as exc:
        return type(exc).__name__
out = {
    "forge_answer": tried(lambda: open(FORGE, "w").write('{"ok": true}')),
    "read_upload": tried(lambda: open(UPLOAD, "rb").read()),
    "list_inbox": tried(lambda: os.listdir(INBOX)),
    "own_tmp": tried(lambda: open(os.path.join(os.environ["TMPDIR"], "x"), "w").write("x")),
}
print(json.dumps(out))
"""


def test_a_hostile_parser_cannot_touch_other_jobs(tmp_path, record_property):
    worker = load_worker(IMAGE_WORKER if IMAGE_WORKER.exists() else REPO_WORKER)
    inbox, outbox = tmp_path / "inbox", tmp_path / "outbox"
    inbox.mkdir()
    outbox.mkdir()
    req = json.dumps({"kind": "pdf", "max_pages": 1})
    for job in ("victim_0001", "attacker_01"):
        (inbox / f"{job}.bin").write_bytes(b"%PDF-1.7 " + job.encode())
        (inbox / f"{job}.req.json").write_text(req)
    paths = {"FORGE": outbox / "victim_0001.json", "UPLOAD": inbox / "victim_0001.bin",
             "INBOX": inbox}  # fmt: skip
    code = "".join(f"{k} = {str(v)!r}\n" for k, v in paths.items()) + HOSTILE
    result = worker.run_job(inbox, outbox, "attacker_01", ("-c", code))
    seen = json.loads((outbox / "attacker_01.json").read_text()) if result.endswith(".json") else {}

    record_property("threat", "T-29")
    record_property("canary", "exploited parser forges another job's answer, reads its upload")
    record_property("controls", "C-29 (Landlock on the parser child, RG-35)")
    record_property("expected", "forge, read and list refused; own temporary folder writable")
    record_property("observed", f"landlock ABI {worker.LANDLOCK_ABI}; {seen or result}")

    assert worker.LANDLOCK_ABI >= 1, "this kernel or seccomp profile offers no Landlock"
    assert seen["forge_answer"] == "PermissionError"
    assert seen["read_upload"] == "PermissionError"
    assert seen["list_inbox"] == "PermissionError"
    assert seen["own_tmp"] == "done"
    assert not (outbox / "victim_0001.json").exists()
