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

The child is confined further than the container (RG-35, review of R-05):

- **Landlock** (Linux 5.13+, no privilege needed). The child may read the system and the
  code, and write only a private temporary folder for its own job. It cannot open the inbox
  (other passengers' uploads) or the outbox (other jobs' answers): its one input is stdin
  and its one output is stdout. Where the kernel has no Landlock, the worker says so at
  start-up and runs with the container's limits only.
- **Its own process group**, killed whole after every job, so a forked helper cannot outlive
  the job that started it.
- A job whose files vanish mid-way (intake gave up on it) is skipped, never fatal to the loop.
"""

from __future__ import annotations

import ctypes
import functools
import json
import os
import shutil
import signal
import subprocess  # noqa: S404 - fixed argv, our own module, no shell
import sys
import tempfile
import threading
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


# --- Landlock (RG-35). Kernel ABI: include/uapi/linux/landlock.h --------------------------
_SYS_CREATE_RULESET, _SYS_ADD_RULE, _SYS_RESTRICT_SELF = 444, 445, 446  # same on x86-64, arm64
_CREATE_RULESET_VERSION = 1
_RULE_PATH_BENEATH = 1
_PR_SET_NO_NEW_PRIVS = 38
_FS_WRITE_FILE, _FS_READ_FILE, _FS_READ_DIR = 1 << 1, 1 << 2, 1 << 3
_FS_REFER, _FS_TRUNCATE = 1 << 13, 1 << 14
_READ = _FS_READ_FILE | _FS_READ_DIR
# Everything up to MAKE_SYM except EXECUTE: which binaries may run is the image's business.
_FS_ABI1 = ((1 << 13) - 1) & ~1
# Folders the parser may read: the OS, Python and our code. Never /inbox, /outbox or /tmp.
READ_ROOTS = ("/usr", "/lib", "/lib64", "/bin", "/sbin", "/etc", "/opt", "/app", "/proc", "/sys")


class _PathBeneath(ctypes.Structure):
    _pack_ = 1
    _fields_ = (("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32))


def _libc():
    return ctypes.CDLL(None, use_errno=True)


def landlock_abi() -> int:
    """The kernel's Landlock ABI version, or 0 where it has none (macOS, Windows, old or
    unconfigured kernels, or a seccomp profile that blocks the calls)."""
    if not sys.platform.startswith("linux"):
        return 0
    try:
        abi = _libc().syscall(_SYS_CREATE_RULESET, None, ctypes.c_size_t(0),
                              ctypes.c_uint32(_CREATE_RULESET_VERSION))  # fmt: skip
    except (OSError, AttributeError):
        return 0
    return max(abi, 0)


def _handled(abi: int) -> int:
    return _FS_ABI1 | (_FS_REFER if abi >= 2 else 0) | (_FS_TRUNCATE if abi >= 3 else 0)


def _confine(abi: int, read_roots: Sequence[str], job_tmp: str) -> None:
    """Runs in the child before exec: from here on it reads only ``read_roots`` and writes only
    ``job_tmp`` (and /dev/null). Raises if anything fails, so the job fails closed."""
    libc = _libc()
    handled = _handled(abi)
    attr = ctypes.c_uint64(handled)  # struct landlock_ruleset_attr, first field only
    ruleset = libc.syscall(_SYS_CREATE_RULESET, ctypes.byref(attr), ctypes.c_size_t(8),
                           ctypes.c_uint32(0))  # fmt: skip
    if ruleset < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset")
    try:
        rules = [(root, _READ) for root in read_roots]
        rules += [("/dev", _READ), ("/dev/null", _FS_READ_FILE | _FS_WRITE_FILE)]
        rules.append((job_tmp, handled))
        for path, access in rules:
            fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
            try:
                if not os.path.isdir(path):
                    access &= _FS_READ_FILE | _FS_WRITE_FILE | _FS_TRUNCATE
                rule = _PathBeneath(access & handled, fd)
                if libc.syscall(_SYS_ADD_RULE, ruleset, _RULE_PATH_BENEATH,
                                ctypes.byref(rule), ctypes.c_uint32(0)) != 0:  # fmt: skip
                    raise OSError(ctypes.get_errno(), f"landlock_add_rule {path}")
            finally:
                os.close(fd)
        if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "PR_SET_NO_NEW_PRIVS")
        if libc.syscall(_SYS_RESTRICT_SELF, ruleset, ctypes.c_uint32(0)) != 0:
            raise OSError(ctypes.get_errno(), "landlock_restrict_self")
    finally:
        os.close(ruleset)


def read_roots() -> list[str]:
    extra = [sys.prefix, sys.base_prefix, *os.environ.get("PYTHONPATH", "").split(os.pathsep)]
    roots = [*READ_ROOTS, *(p for p in extra if p and os.path.isabs(p))]
    return list(dict.fromkeys(r for r in roots if os.path.exists(r)))


# Only inside the sandbox image: on a developer machine or a CI runner the code lives elsewhere.
LANDLOCK_ABI = landlock_abi() if os.environ.get("NILEAIR_IN_SANDBOX") == "1" else 0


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


def _preexec(roots: Sequence[str], job_tmp: str) -> None:  # runs in the child before exec
    _limits()
    if LANDLOCK_ABI:
        _confine(LANDLOCK_ABI, roots, job_tmp)


def _kill_group(pid: int) -> None:
    """The child leads its own process group (start_new_session): end everything in it."""
    if hasattr(os, "killpg"):
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass  # already gone


def _run_child(argv: list[str], data: bytes, job_tmp: str) -> tuple[int, bytes] | None:
    """Exit code and stdout, or None on timeout. The whole process group dies either way.

    The worker waits for the child, not for the end of its output: a helper the child started
    could hold the pipe open and turn every job into a timeout. Killing the group closes it.
    """
    posix = os.name == "posix"
    proc = subprocess.Popen(  # noqa: S603 - fixed argv
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**_child_env(), "TMPDIR": job_tmp},
        start_new_session=posix,
        preexec_fn=functools.partial(_preexec, read_roots(), job_tmp) if posix else None,  # noqa: PLW1509
    )
    chunks: list[bytes] = []

    def feed() -> None:
        try:
            proc.stdin.write(data)
            proc.stdin.close()
        except OSError:
            pass  # the child stopped reading: its exit code says what happened

    def drain() -> None:
        chunks.append(proc.stdout.read(MAX_RESULT_BYTES + 1))
        proc.stdout.read()  # discard the rest, so the child never blocks on a full pipe

    threads = [threading.Thread(target=f, daemon=True) for f in (feed, drain)]
    for t in threads:
        t.start()
    try:
        proc.wait(timeout=TIMEOUT_S)
        timed_out = False
    except subprocess.TimeoutExpired:
        timed_out = True
    _kill_group(proc.pid)
    if timed_out:
        proc.kill()
    proc.wait()
    for t in threads:
        t.join(5)
    if timed_out:
        return None
    if threads[1].is_alive():  # a helper that left the group still holds the pipe
        return -1, b""
    return proc.returncode, chunks[0] if chunks else b""


def run_job(inbox: Path, outbox: Path, job: str, parser: Sequence[str] = PARSER) -> str:
    """Process one job; return the result file's name."""
    req = _read_request(inbox / f"{job}.req.json")
    upload = inbox / f"{job}.bin"
    data = None
    try:
        if upload.stat().st_size <= MAX_UPLOAD_BYTES:
            data = upload.read_bytes()  # intake may delete a timed-out job at any moment
    except OSError:
        pass
    if req is None or data is None:
        _write(outbox, f"{job}.failed", b"bad_request")
        return f"{job}.failed"
    kind, pages = req
    argv = [sys.executable, *parser, "--kind", kind, "--max-pages", str(pages)]
    job_tmp = tempfile.mkdtemp(prefix="job-")
    try:
        result = _run_child(argv, data, job_tmp)
    except (OSError, subprocess.SubprocessError):
        result = (-1, b"")  # could not start or confine the child: fail closed
    finally:
        shutil.rmtree(job_tmp, ignore_errors=True)
    if result is None:
        _write(outbox, f"{job}.failed", b"timeout")
        return f"{job}.failed"
    returncode, out = result
    if returncode != 0:
        _write(outbox, f"{job}.failed", b"crashed")
        return f"{job}.failed"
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
    if os.environ.get("NILEAIR_IN_SANDBOX") != "1":
        print("parser sandbox: not in the sandbox image; children are not confined", flush=True)
    elif LANDLOCK_ABI:
        print(f"parser sandbox: children confined by Landlock ABI {LANDLOCK_ABI}", flush=True)
    else:
        print("parser sandbox: WARNING no Landlock in this kernel; container limits only",
              flush=True)  # fmt: skip
    while True:
        for job in pending(inbox, outbox):
            try:
                result = run_job(inbox, outbox, job).rsplit(".", 1)[1]
            except OSError as exc:  # e.g. the outbox briefly unwritable: retry next round
                result = f"error {type(exc).__name__}"
            print(f"job {job}: {result}", flush=True)  # never file content
        time.sleep(POLL_S)


if __name__ == "__main__":
    raise SystemExit(main())
