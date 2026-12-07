"""How intake reaches the parser. Intake only ever receives the parser's JSON.

- ``InProcessRunner``: same process, **for tests and development only** (no isolation,
  no resource limits).
- ``SubprocessRunner``: a child process with a timeout and a minimal environment, so the
  parser never sees an API key or any other secret. On POSIX (the sandbox and CI) the child
  also gets an address-space and a CPU-time limit, so a hostile file that makes the parser
  balloon is killed (review I-4). Windows has no rlimits; there it relies on the timeout.
- ``SandboxRunner``: Rinal's no-network container (C-29, RG-19), which runs
  ``intake.parser.cli`` unchanged. A container with no network cannot take requests, so the
  two sides exchange files over the inbox and outbox volumes, by the K8 protocol written in
  ``contracts.runtime``. This is the runner production uses (R-05a).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import secrets
import stat
import subprocess  # noqa: S404 - runs our own parser module, never a shell
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError

from intake.models import Reason, UploadKind
from intake.parser import parse_document
from intake.parser.ocr import OcrEngine
from intake.parser.result import ParseResult

_SERVICES = Path(__file__).resolve().parent.parent
_PACKAGES = _SERVICES.parent / "packages"
_PASSED_THROUGH = ("SYSTEMROOT", "PATH")  # Python needs these to start on Windows
_POSIX = os.name == "posix"
CHILD_MEMORY_BYTES = 1024**3  # address space for one parse: far above a receipt's needs
SANDBOX_TIMEOUT_S = 40.0  # the sandbox allows a parse 30 s; nginx gives up on a request at 60 s
SANDBOX_MAX_RESULT_BYTES = 2 * 1024 * 1024  # the sandbox's own cap on one result

logger = logging.getLogger("intake")


def _resource_module() -> Any:
    import resource  # POSIX only

    return resource


def resource_limiter(resource: Any, timeout_s: float) -> Callable[[], None]:
    """Run in the child before it starts: cap its memory and its CPU time."""
    cpu_seconds = int(timeout_s) + 1

    def apply() -> None:
        resource.setrlimit(resource.RLIMIT_AS, (CHILD_MEMORY_BYTES, CHILD_MEMORY_BYTES))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))

    return apply


class ParserRunner(Protocol):
    def parse(self, content: bytes, kind: UploadKind, max_pages: int) -> ParseResult: ...


class InProcessRunner:
    def __init__(self, ocr: OcrEngine | None = None) -> None:
        self.ocr = ocr

    def parse(self, content: bytes, kind: UploadKind, max_pages: int) -> ParseResult:
        return parse_document(content, kind, max_pages=max_pages, ocr=self.ocr)


def child_env(ocr_mode: str) -> dict[str, str]:
    """Only what the parser needs. No API keys, token keys or database settings."""
    env = {
        "PYTHONPATH": os.pathsep.join([str(_SERVICES), str(_PACKAGES)]),
        "NILEAIR_PARSER_OCR": ocr_mode,
    }
    for name in _PASSED_THROUGH:
        if name in os.environ:
            env[name] = os.environ[name]
    return env


class SubprocessRunner:
    def __init__(self, ocr_mode: str = "tesseract", timeout_s: float = 30.0) -> None:
        self.ocr_mode = ocr_mode
        self.timeout_s = timeout_s

    def parse(self, content: bytes, kind: UploadKind, max_pages: int) -> ParseResult:
        failed = ParseResult(ok=False, error=Reason.UNPARSEABLE, kind=kind)
        command = [sys.executable, "-m", "intake.parser.cli", "--kind", kind.value,
                   "--max-pages", str(max_pages)]  # fmt: skip
        limits = resource_limiter(_resource_module(), self.timeout_s) if _POSIX else None
        try:
            proc = subprocess.run(  # noqa: S603 - fixed argv, our own module, no shell
                command,
                input=content,
                capture_output=True,
                timeout=self.timeout_s,
                env=child_env(self.ocr_mode),
                check=False,
                preexec_fn=limits,  # noqa: PLW1509 - only sets rlimits; no threads exist yet
            )
        except (subprocess.TimeoutExpired, OSError):
            return failed
        if proc.returncode != 0:
            return failed
        try:
            result = ParseResult.model_validate_json(proc.stdout)
        except ValidationError:
            return failed
        return result if result.kind is kind else failed


def _read_plain_file(path: Path, limit: int) -> bytes:
    """At most ``limit`` bytes of a regular file, or ``b""`` for anything else. The outbox is
    writable from inside the sandbox, so an exploited parser could leave a named pipe there
    (a plain open would block forever), a folder, or a link; none of them is an answer."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags | getattr(os, "O_BINARY", 0))
    except OSError:
        return b""
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return b""
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read(limit)
    except OSError:
        return b""
    finally:
        os.close(fd)


def _write_atomically(folder: Path, name: str, data: bytes) -> None:
    """Write under a temporary name, then rename: the other side never sees half a file."""
    tmp = folder / f".{name}.tmp"
    tmp.write_bytes(data)
    os.replace(tmp, folder / name)


class SandboxRunner:
    """Parse in the parser sandbox. For each file, a fresh job ID; intake writes ``<job>.bin``
    and then ``<job>.req.json`` to the inbox and waits for ``<job>.json`` (the parser's
    ``ParseResult``) or ``<job>.failed`` in the outbox. Afterwards it deletes all of the job's
    files, whatever happened.

    - A ``.failed`` answer, a result that is too large, not a ``ParseResult`` or of another
      file type: ``unparseable``. The file itself was the problem.
    - No answer in time, or no inbox to write to: ``parser_unavailable``. The sandbox is down
      or busy; the passenger may retry, and the attempt is not counted against them.
    """

    def __init__(
        self,
        inbox: Path,
        outbox: Path,
        *,
        timeout_s: float = SANDBOX_TIMEOUT_S,
        poll_s: float = 0.2,
    ) -> None:
        self.inbox, self.outbox = Path(inbox), Path(outbox)
        self.timeout_s, self.poll_s = timeout_s, poll_s

    def parse(self, content: bytes, kind: UploadKind, max_pages: int) -> ParseResult:
        job = secrets.token_hex(16)  # 32 hex characters: matches contracts.runtime.SANDBOX_JOB_ID
        files = [
            self.inbox / f"{job}.bin",
            self.inbox / f"{job}.req.json",  # inbox first: the sandbox never runs a job twice
            self.outbox / f"{job}.json",
            self.outbox / f"{job}.failed",
        ]
        try:
            try:
                _write_atomically(self.inbox, f"{job}.bin", content)
                request = {"kind": kind.value, "max_pages": max_pages}
                _write_atomically(self.inbox, f"{job}.req.json", json.dumps(request).encode())
            except OSError:
                logger.warning("intake.parser_unavailable kind=%s cause=inbox", kind)
                return ParseResult(ok=False, error=Reason.PARSER_UNAVAILABLE, kind=kind)
            answer = self._wait(job)
            if answer is None:
                logger.warning("intake.parser_unavailable kind=%s cause=timeout", kind)
                return ParseResult(ok=False, error=Reason.PARSER_UNAVAILABLE, kind=kind)
            return self._checked(answer, kind)
        finally:
            for path in files:
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)

    def _wait(self, job: str) -> bytes | None:
        """The result's bytes, ``b""`` for a ``.failed`` answer, or None if none came in time."""
        result, failed = self.outbox / f"{job}.json", self.outbox / f"{job}.failed"
        deadline = time.monotonic() + self.timeout_s
        while True:
            if result.exists():  # renamed into place whole, so never half written
                return _read_plain_file(result, SANDBOX_MAX_RESULT_BYTES + 1)
            if failed.exists():
                return b""
            if time.monotonic() >= deadline:
                return None
            time.sleep(self.poll_s)

    @staticmethod
    def _checked(answer: bytes, kind: UploadKind) -> ParseResult:
        failed = ParseResult(ok=False, error=Reason.UNPARSEABLE, kind=kind)
        if not answer or len(answer) > SANDBOX_MAX_RESULT_BYTES:
            return failed
        try:
            result = ParseResult.model_validate_json(answer)
        except ValidationError:
            return failed
        return result if result.kind is kind else failed
