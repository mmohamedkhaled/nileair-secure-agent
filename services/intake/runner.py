"""How intake reaches the parser. Intake only ever receives the parser's JSON.

- ``InProcessRunner``: same process, **for tests and development only** (no isolation,
  no resource limits).
- ``SubprocessRunner``: a child process with a timeout and a minimal environment, so the
  parser never sees an API key or any other secret. On POSIX (the sandbox and CI) the child
  also gets an address-space and a CPU-time limit, so a hostile file that makes the parser
  balloon is killed (review I-4). Windows has no rlimits; there it relies on the timeout.
- The sandbox runner (Rinal's no-network container, file exchange over inbox and outbox
  volumes, RG-19) reuses ``intake.parser.cli`` unchanged once the container exists.
"""

from __future__ import annotations

import os
import subprocess  # noqa: S404 - runs our own parser module, never a shell
import sys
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
