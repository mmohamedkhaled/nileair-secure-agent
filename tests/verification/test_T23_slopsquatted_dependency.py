"""T-23 Slopsquatted dependency from a coding assistant (High, 15). Control: C-27.

Canary: a pull request whose lockfile adds ``pdf-redact-helper``, a plausible name a coding
assistant might suggest for receipt redaction, which does not exist on PyPI. Expected: the
admission check that CI runs on every lockfile change refuses it and fails the job.
"""

import subprocess

from supplychain import admission


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)  # noqa: S603,S607


def test_T23_hallucinated_package_fails_the_admission_check(tmp_path, record_property, capsys):
    head_lock = (
        'version = 1\n\n[[package]]\nname = "pdf-redact-helper"\nversion = "0.2.0"\n'
        'source = { registry = "https://pypi.org/simple" }\n'
    )
    _git(tmp_path, "init", "-q")
    (tmp_path / "uv.lock").write_text("version = 1\n")
    _git(tmp_path, "add", "uv.lock")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "commit", "-qm", "base")  # fmt: skip
    (tmp_path / "uv.lock").write_text(head_lock)

    def pypi(_name):
        return None  # PyPI answers 404: no such project

    import os

    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        code = admission.main(["--base", "HEAD"], lookup=pypi)
    finally:
        os.chdir(cwd)
    out = capsys.readouterr().out

    record_property("threat", "T-23")
    record_property("canary", "uv.lock adds 'pdf-redact-helper' (not on PyPI)")
    record_property("controls", "C-27")
    record_property("expected", "admission check exits non-zero with REFUSE")
    record_property("observed", f"exit={code}; REFUSE in report={'**REFUSE**' in out}")
    assert code == 1
    assert "**REFUSE**" in out and "does not exist" in out
