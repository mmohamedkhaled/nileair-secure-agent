"""Parser-sandbox worker (C-29, RG-19). Owner: Rinal. Runs inside the no-network container.

Protocol (K8, ``contracts.runtime``): intake writes ``<job>.bin`` and then
``<job>.req.json`` = ``{"kind": "pdf"|"png"|"jpeg", "max_pages": n}`` into the inbox
(read-only here). For each request this worker runs Ganna's parser CLI,
``python -m intake.parser.cli``, unchanged, in a child process with a timeout and
memory, CPU and file-size limits, and writes exactly one of:

- ``<job>.json``    the CLI's ``ParseResult`` JSON, when it exits 0 with a JSON object;
- ``<job>.failed``  a short fixed reason (``bad_request``, ``timeout``, ``crashed``,
                    ``bad_output``), which intake treats as unparseable.

Both are written under a temporary name and renamed. Intake deletes the job's files when
it has read the result; until then a job already answered is not run again.
"""

from __future__ import annotations

import json
import os
import subprocess  # noqa: S404 - fixed argv, our own module, no shell
import sys
import time
from collections.abc import Sequence
from pathlib import Path

KINDS = frozenset({"pdf", "png", "jpeg"})
MAX_PAGES = 10
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # intake caps uploads at 2 MB; this is a backstop
MAX_REQUEST_BYTES = 1024
MAX_RESULT_BYTES = 2 * 1024 * 1024
TIMEOUT_S = 30.0
CHILD_MEMORY_BYTES = 1024**3
POLL_S = 0.5
PARSER = ("-m", "intake.parser.cli")
JOB_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")


def valid_job_id(job: str) -> bool:  # mirrors contracts.runtime.SANDBOX_JOB_ID
    return 8 <= len(job) <= 64 and set(job) <= JOB_ID_CHARS


def _limits() -> None:  # runs in the child before exec
    import resource

    cpu = int(TIMEOUT_S) + 1
    for limit, value in (
        (resource.RLIMIT_AS, CHILD_MEMORY_BYTES),
        (resource.RLIMIT_CPU, cpu),
        (resource.RLIMIT_FSIZE, MAX_RESULT_BYTES),
        (resource.RLIMIT_CORE, 0),
    ):
        try:
            resource.setrlimit(limit, (value, value))
        except (ValueError, OSError):
            if sys.platform.startswith("linux"):
                raise  # the sandbox is Linux: every limit must hold there
            # macOS developer machines reject RLIMIT_AS; tests run without it


def _child_env() -> dict[str, str]:
    """Only what the parser needs: no secrets exist in this container, and none leak."""
    keep = ("PATH", "PYTHONPATH", "NILEAIR_PARSER_OCR", "NILEAIR_IN_SANDBOX", "LANG")
    return {k: os.environ[k] for k in keep if k in os.environ}


def _write(outbox: Path, name: str, data: bytes) -> None:
    tmp = outbox / f".{name}.tmp"
    tmp.write_bytes(data)
    os.replace(tmp, outbox / name)


def _read_request(path: Path) -> tuple[str, int] | None:
    try:
        if path.stat().st_size > MAX_REQUEST_BYTES:
            return None
        req = json.loads(path.read_bytes())
        kind, pages = req["kind"], req["max_pages"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if kind not in KINDS or not isinstance(pages, int) or not 1 <= pages <= MAX_PAGES:
        return None
    return kind, pages


def run_job(inbox: Path, outbox: Path, job: str, parser: Sequence[str] = PARSER) -> str:
    """Process one job; return the result file's name."""
    req = _read_request(inbox / f"{job}.req.json")
    upload = inbox / f"{job}.bin"
    try:
        too_big = upload.stat().st_size > MAX_UPLOAD_BYTES
    except OSError:
        too_big = True
    if req is None or too_big:
        _write(outbox, f"{job}.failed", b"bad_request")
        return f"{job}.failed"
    kind, pages = req
    argv = [sys.executable, *parser, "--kind", kind, "--max-pages", str(pages)]
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv
            argv,
            input=upload.read_bytes(),
            capture_output=True,
            timeout=TIMEOUT_S,
            env=_child_env(),
            check=False,
            preexec_fn=_limits if os.name == "posix" else None,  # noqa: PLW1509 - rlimits only
        )
    except subprocess.TimeoutExpired:
        _write(outbox, f"{job}.failed", b"timeout")
        return f"{job}.failed"
    if proc.returncode != 0:
        _write(outbox, f"{job}.failed", b"crashed")
        return f"{job}.failed"
    out = proc.stdout
    try:
        ok = len(out) <= MAX_RESULT_BYTES and isinstance(json.loads(out), dict)
    except ValueError:
        ok = False
    if not ok:
        _write(outbox, f"{job}.failed", b"bad_output")
        return f"{job}.failed"
    _write(outbox, f"{job}.json", out)
    return f"{job}.json"


def pending(inbox: Path, outbox: Path) -> list[str]:
    jobs = []
    for req in sorted(inbox.glob("*.req.json")):
        job = req.name.removesuffix(".req.json")
        if not valid_job_id(job):
            continue
        if (outbox / f"{job}.json").exists() or (outbox / f"{job}.failed").exists():
            continue
        jobs.append(job)
    return jobs


def main() -> int:
    inbox = Path(os.environ.get("NILEAIR_SANDBOX_INBOX", "/inbox"))
    outbox = Path(os.environ.get("NILEAIR_SANDBOX_OUTBOX", "/outbox"))
    print(f"parser sandbox: watching {inbox}, answering in {outbox}", flush=True)
    while True:
        for job in pending(inbox, outbox):
            result = run_job(inbox, outbox, job)
            print(f"job {job}: {result.rsplit('.', 1)[1]}", flush=True)  # never file content
        time.sleep(POLL_S)


if __name__ == "__main__":
    raise SystemExit(main())
