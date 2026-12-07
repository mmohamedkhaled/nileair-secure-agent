"""Admission rule: lock diffs and verdicts, with a fake PyPI (no network)."""

from datetime import UTC, datetime, timedelta

from supplychain import admission
from supplychain.admission import Level, PackageInfo

NOW = datetime(2026, 12, 7, tzinfo=UTC)


def lock(*pkgs):
    body = 'version = 1\n\n[[package]]\nname = "nileair"\nversion = "0.1.0"\n'
    body += 'source = { editable = "." }\n'
    for name, ver in pkgs:
        body += f'\n[[package]]\nname = "{name}"\nversion = "{ver}"\n'
        body += 'source = { registry = "https://pypi.org/simple" }\n'
    return body


def fake_pypi(**projects):
    def lookup(name):
        return projects.get(admission.normalize(name))

    return lookup


def established(name, years=5):
    return PackageInfo(name, NOW - timedelta(days=365 * years), 40, "https://github.com/x/y", "x")


def test_only_added_registry_packages_are_listed():
    base = admission.lock_packages(lock(("fastapi", "0.165.0")))
    head = admission.lock_packages(lock(("fastapi", "0.165.1"), ("Pdf_Plumber", "0.11")))
    assert admission.added(base, head) == {"pdf-plumber": "0.11"}
    assert "nileair" not in head


def test_a_name_that_does_not_exist_is_refused():
    v = admission.assess("pdf-redact-helper", "1.0", fake_pypi(), admission.WELL_KNOWN, NOW)
    assert v.level is Level.REFUSE
    assert "does not exist" in v.reasons[0]


def test_a_young_lookalike_is_refused_an_old_lookalike_needs_review():
    young = PackageInfo("pdfplumbr", NOW - timedelta(days=3), 1, None, "")
    v = admission.assess("pdfplumbr", "0.1", fake_pypi(pdfplumbr=young), {"pdfplumber"}, NOW)
    assert v.level is Level.REFUSE
    old = established("httpx2")
    v = admission.assess("httpx2", "2.16", fake_pypi(httpx2=old), {"httpx"}, NOW)
    assert v.level is Level.REVIEW


def test_separator_tricks_count_as_lookalikes():
    assert admission.lookalikes("python_multipart", {"python-multipart"}) == []
    assert admission.lookalikes("pythonmultipart", {"python-multipart"}) == ["python-multipart"]
    assert admission.lookalikes("requets", {"requests"}) == ["requests"]
    assert admission.lookalikes("ruff", {"rich"}) == []


def test_an_established_package_is_ok_and_the_report_lists_it():
    v = admission.assess("faker", "40.69", fake_pypi(faker=established("Faker")), set(), NOW)
    assert v.level is Level.OK
    text = admission.report([v])
    assert "`faker`" in text and "**OK**" in text
