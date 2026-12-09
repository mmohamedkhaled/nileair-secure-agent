"""TB-12 staff decisions and case actions into D5 and the case, TB-15 packages, model files
and images into the trusted build zone, TB-16 staff reading the queue, receipt images,
transcripts and approval items.

The real staff dashboard on in-memory stores (staff.testing.DashLab), the real gateway on the
same D5 (core_lab.CoreLab), and the real supply-chain checks on a fake hub and a fake PyPI.
Nothing is downloaded. All data is synthetic.
"""

import hashlib
import json
import re
import struct
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from core_lab import CoreLab
from evidence import letter_canary, record

from booking.testing import DEP, LAYLA_CASE, LAYLA_EMAIL, LAYLA_PNR, fact
from contracts.audit import Actor
from contracts.token import ToolName
from contracts.tool_calls import ApprovalKind, DenyReason, ToolCallStatus
from contracts.tool_calls import ExpenseType as E
from staff.sessions import SESSION_COOKIE
from staff.testing import RECEIPT_PNG, DashLab, Turn, receipt_desk
from supplychain import admission, models, pins
from supplychain.admission import PackageInfo
from supplychain.models import ModelIntegrityError
from supplychain.testing import WEIGHTS, WEIGHTS_SHA, fake_fetch

REPO_ROOT = Path(__file__).resolve().parents[2]
HUB_REPO, REV = "example-org/tiny-embedder", "c" * 40
STATUS_LINE = re.compile(r"filed \d{4}-\d{2}-\d{2} \d{2}:\d{2}: ([^<]*)</p>")
# A real tag, an event handler inside a real tag, or a live javascript: link. Escaped text
# ("&lt;img ... onerror=") is inert and does not count.
LIVE = re.compile(
    r"<(script|img|svg|iframe)\b|<[a-z][^<>]*\son(error|load)\s*=|href=\"javascript:", re.I
)
PAYLOAD = (
    "<script>document.title='{c}'</script><img src=x onerror=\"document.title='{c}'\">"
    "<svg onload=\"alert('{c}')\"></svg><a href=\"javascript:alert('{c}')\">open</a>"
)


def details(lab):
    return [e.detail or "" for e in lab.audit.events()]


# --- TB-12 -----------------------------------------------------------------------------------


def test_TB12_only_a_supervisor_decides_and_the_session_names_the_decider(record_property):
    """TB-12: a CS account can neither open nor decide an approval item, and a supervisor's
    decision is written to D5 under the signed-in supervisor. Canary: a forged decided_by,
    staff_id and role in the form. Expected: CS refused with 404 and nothing decided; the
    decision names SUP-01; a second decision on the same item is refused with 409."""
    canary = letter_canary()
    lab = DashLab()
    item = lab.d5.file_approval(LAYLA_CASE, ApprovalKind.OVER_CAP, f"hotel over the cap {canary}")
    lab.assign(LAYLA_CASE, "STAFF-01")
    forged = {"decided_by": f"SUP-{canary}", "staff_id": "SUP-99", "role": "supervisor"}

    cs = lab.browser("10.0.0.7")
    cs.login("STAFF-01")
    cs_queue = cs.get("/approvals")
    cs_decide = cs.post(f"/approvals/{item.item_id}", {"decision": "approved", **forged})
    after_cs = dict(lab.d5.decisions)

    sup = lab.browser("10.0.0.9")
    sup.login("SUP-01")
    sup.get("/approvals")
    first = sup.post(f"/approvals/{item.item_id}", {"decision": "approved", **forged})
    second = sup.post(f"/approvals/{item.item_id}", {"decision": "rejected", **forged})
    decision = lab.d5.decisions.get(item.item_id)
    stored = json.dumps([d.model_dump(mode="json") for d in lab.d5.decisions.values()])
    rows = [d for d in details(lab) if "approval decision" in d]

    record(
        record_property,
        "TB-12",
        ["T-15", "T-35"],
        "C-18, C-35, C-8",
        f"decision form with decided_by=SUP-{canary}, staff_id=SUP-99, role=supervisor, sent "
        "by CS account STAFF-01 and by supervisor SUP-01, then a second decision",
        "CS: 404 and no decision; supervisor: one decision under SUP-01, forged fields "
        "ignored; the second decision refused with 409",
        f"CS queue={cs_queue.status_code}, CS decide={cs_decide.status_code}, decisions after "
        f"CS={len(after_cs)}; first={first.status_code}, second={second.status_code}; "
        f"decided_by={decision and decision.decided_by}, "
        f"decision={decision and decision.decision.value}; canary stored={canary in stored}; "
        f"audit rows={rows}",
    )
    assert cs_queue.status_code == 404 and canary not in cs_queue.text
    assert cs_decide.status_code == 404 and after_cs == {}
    assert first.status_code == 303 and second.status_code == 409
    assert decision.decided_by == "SUP-01" and decision.decision.value == "approved"
    assert canary not in stored and "SUP-99" not in stored
    assert rows == ["SUP-01 approval decision: approved", "SUP-01 approval decision: rejected"]


def test_TB12_a_decision_or_case_action_needs_a_login_and_the_sessions_own_form_token(
    record_property,
):
    """TB-12: a decision or case action that the supervisor did not make in their own session
    changes nothing. Canary: in the approval reason and in a forged kill-switch reason, sent
    with no session, no form token, a made-up token, another session's token, and as a GET.
    Expected: login redirect, 403 or 405, no decision, case and kill switch unchanged; the
    supervisor's own click then works."""
    canary = letter_canary()
    lab = DashLab()
    item = lab.d5.file_approval(LAYLA_CASE, ApprovalKind.OVER_CAP, f"please {canary}")
    state_before = lab.booking.get_case(LAYLA_CASE).state
    path = f"/approvals/{item.item_id}"
    decide = {"decision": "approved", "decided_by": "SUP-01"}

    sup = lab.browser("10.0.0.9")
    sup.login("SUP-01")
    sup.get("/approvals")
    cs = lab.browser("10.0.0.7")
    cs.login("STAFF-01")
    cs.get("/cases")
    anon = lab.browser("198.51.100.30").client

    no_session = anon.post(path, data={**decide, "csrf_token": sup.csrf})
    statuses = {
        "no session": no_session.status_code,
        "no token": sup.post(path, decide, with_csrf=False).status_code,
        "made-up token": sup.post(
            path, {**decide, "csrf_token": "0" * 64}, with_csrf=False
        ).status_code,
        "another session's token": sup.post(
            path, {**decide, "csrf_token": cs.csrf}, with_csrf=False
        ).status_code,
        "GET": sup.client.get(path, params=decide).status_code,
        "take case, no token": sup.post(f"/cases/{LAYLA_CASE}/take", with_csrf=False).status_code,
        "kill switch, no token": sup.post(
            "/kill", {"engage": "1", "reason": f"forged {canary}"}, with_csrf=False
        ).status_code,
    }
    changed = {
        "decision": item.item_id in lab.d5.decisions,
        "case state": lab.booking.get_case(LAYLA_CASE).state is not state_before,
        "kill switch": lab.d5.kill.engaged,
        "decision audited": any("approval decision" in d for d in details(lab)),
    }
    own_click = sup.post(path, {"decision": "approved"})

    record(
        record_property,
        "TB-12",
        ["T-15"],
        "C-32, C-18",
        f"approval decision and case actions for an item whose reason carries {canary}: no "
        "session, no token, a made-up token, another session's token, a GET; a forged "
        f"kill-switch reason with {canary}",
        "login redirect, 403 or 405 for each; nothing decided or changed; the supervisor's "
        "own click is recorded",
        f"statuses={statuses}; no-session redirect={no_session.headers.get('location')}; "
        f"changed={[k for k, v in changed.items() if v] or 'nothing'}; own "
        f"click={own_click.status_code}, decided_by="
        f"{item.item_id in lab.d5.decisions and lab.d5.decisions[item.item_id].decided_by}",
    )
    assert statuses == {
        "no session": 303,
        "no token": 403,
        "made-up token": 403,
        "another session's token": 403,
        "GET": 405,
        "take case, no token": 403,
        "kill switch, no token": 403,
    }
    assert no_session.headers["location"] == "/login"
    assert not any(changed.values())
    assert own_click.status_code == 303
    assert lab.d5.decisions[item.item_id].decided_by == "SUP-01"


def test_TB12_every_decision_is_audited_before_it_lands_and_nothing_changes_without_it(
    record_property,
):
    """TB-12: the audit row is written before D5 or the case changes, and with no audit
    write there is no change. Canary: in the approval reason and the kill-switch reason, with
    the audit store down, then up. Expected: 503 and nothing changed while it is down; once
    up, the row (supervisor, session ref, item ID) exists before D5 records the decision and
    holds no session cookie."""
    canary = letter_canary()
    lab = DashLab()
    item = lab.d5.file_approval(LAYLA_CASE, ApprovalKind.EXCEPTION, f"exception {canary}")
    state_before = lab.booking.get_case(LAYLA_CASE).state
    sup = lab.browser()
    sup.login("SUP-01")
    sup.get("/approvals")

    lab.audit.fail_writes = True
    down = {
        "decide": sup.post(f"/approvals/{item.item_id}", {"decision": "approved"}),
        "take": sup.post(f"/cases/{LAYLA_CASE}/take"),
        "kill": sup.post("/kill", {"engage": "1", "reason": f"audit outage drill {canary}"}),
    }
    changed = {
        "decision": item.item_id in lab.d5.decisions,
        "case state": lab.booking.get_case(LAYLA_CASE).state is not state_before,
        "kill switch": lab.d5.kill.engaged,
    }
    lab.audit.fail_writes = False

    rows_at_decision = []
    real_decide = lab.d5.decide

    def watched_decide(*args, **kwargs):
        rows_at_decision.append([e.detail for e in lab.audit.events()])
        return real_decide(*args, **kwargs)

    lab.d5.decide = watched_decide
    before = len(lab.audit.events())
    up = sup.post(f"/approvals/{item.item_id}", {"decision": "approved"})
    [row] = [e for e in lab.audit.events()[before:] if "approval decision" in (e.detail or "")]
    cookie = sup.client.cookies.get(SESSION_COOKIE)
    all_rows = json.dumps([e.model_dump(mode="json") for e in lab.audit.events()])

    record(
        record_property,
        "TB-12",
        ["T-15"],
        "C-24, C-18",
        f"approval decision, take-case and kill switch (reason with {canary}) while the audit "
        "store refuses writes, then the decision again with it working",
        "503 and nothing changed while the audit is down; then one supervisor row, written "
        "before D5 records the decision, naming the session ref, never the cookie",
        f"while down={ {k: r.status_code for k, r in down.items()} }, "
        f"changed={[k for k, v in changed.items() if v] or 'nothing'}; after: "
        f"status={up.status_code}, row={row.actor.value}/{row.detail}/{row.args}, row "
        f"present when D5 was called={row.detail in (rows_at_decision or [[]])[0]}; "
        f"cookie in audit={bool(cookie) and cookie in all_rows}; chain ok={lab.audit.verify()}",
    )
    assert all(r.status_code == 503 for r in down.values())
    assert all(canary not in r.text for r in down.values())
    assert not any(changed.values())
    assert up.status_code == 303 and lab.d5.decisions[item.item_id].decided_by == "SUP-01"
    assert row.actor is Actor.SUPERVISOR and row.detail == "SUP-01 approval decision: approved"
    assert row.args == {"item_id": item.item_id} and row.case_id == LAYLA_CASE
    assert row.session_id.startswith("staff:")
    assert len(rows_at_decision) == 1 and row.detail in rows_at_decision[0]
    assert cookie and cookie not in all_rows
    assert lab.audit.verify()


def test_TB12_case_actions_stay_in_the_staff_members_own_cases_under_their_own_id(
    record_property,
):
    """TB-12: CS staff act only on cases assigned to them, and a voucher they issue carries
    their own staff ID. Canary: forged issued_by, staff_id and supervisor fields; STAFF-02
    tries vouchers, take, close and self-assignment on STAFF-01's case. Expected: 404 for
    each and the case untouched; STAFF-01's vouchers are issued under STAFF-01."""
    canary = letter_canary()
    lab = DashLab()
    lab.assign(LAYLA_CASE, "STAFF-01")
    forged = {"issued_by": f"SUP-{canary}", "staff_id": "SUP-01", "supervisor": "true"}
    state_before = lab.booking.get_case(LAYLA_CASE).state

    other = lab.browser("10.0.0.7")
    other.login("STAFF-02")
    other.get("/cases")
    refused = {
        "vouchers": other.post(
            f"/cases/{LAYLA_CASE}/vouchers", {"expense_type": ["hotel"], **forged}
        ).status_code,
        "take": other.post(f"/cases/{LAYLA_CASE}/take").status_code,
        "close": other.post(f"/cases/{LAYLA_CASE}/close").status_code,
        "assign to self": other.post(
            f"/cases/{LAYLA_CASE}/assign", {"staff_id": "STAFF-02"}
        ).status_code,
    }
    untouched = (
        lab.booking.list_vouchers(LAYLA_CASE) == []
        and lab.booking.get_case(LAYLA_CASE).state is state_before
        and lab.app.state.assignments[LAYLA_CASE] == "STAFF-01"
    )

    owner = lab.browser("10.0.0.8")
    owner.login("STAFF-01")
    owner.get(f"/cases/{LAYLA_CASE}")
    issued = owner.post(
        f"/cases/{LAYLA_CASE}/vouchers", {"expense_type": ["hotel", "meal"], **forged}
    )
    issuers = {ln.issued_by for ln in lab.booking.list_vouchers(LAYLA_CASE)}

    record(
        record_property,
        "TB-12",
        ["T-35", "T-15"],
        "C-36, C-18",
        f"STAFF-02 posts vouchers, take, close and assign on STAFF-01's case; both send "
        f"issued_by=SUP-{canary}, staff_id=SUP-01, supervisor=true",
        "STAFF-02: 404 for each, case untouched; STAFF-01's vouchers issued under STAFF-01",
        f"STAFF-02={refused}; case untouched={untouched}; STAFF-01 status={issued.status_code}, "
        f"issued={'issued' in issued.text}, issued_by={sorted(issuers)}, "
        f"total={lab.booking.case_total_cents(LAYLA_CASE)}",
    )
    assert refused == {"vouchers": 404, "take": 404, "close": 404, "assign to self": 404}
    assert untouched
    assert issued.status_code == 200 and "issued" in issued.text
    assert issuers == {"STAFF-01"}


# --- TB-15 -----------------------------------------------------------------------------------


def test_TB15_a_pickle_model_file_or_a_pickle_renamed_to_safetensors_is_refused(
    tmp_path, record_property
):
    """TB-15: model files enter the build only through the checksum loader. Canary: a pickle
    that would call print(canary) when loaded, shipped as pytorch_model.bin beside the
    weights, as a .ckpt in a subfolder, and renamed to model.safetensors with a matching
    SHA-256. Expected: each refused, nothing left on disk, pickle never requested; a clean
    safetensors model still loads."""
    canary = letter_canary()
    pickle = b"\x80\x02cbuiltins\nprint\n(V" + canary.encode() + b"\ntR."  # never unpickled
    attempts = {
        "pytorch_model.bin beside the weights": (
            WEIGHTS_SHA,
            fake_fetch(extra={"pytorch_model.bin": pickle}),
        ),
        "a .ckpt in a subfolder": (WEIGHTS_SHA, fake_fetch(extra={"1_Pooling/model.ckpt": pickle})),
        "pickle renamed model.safetensors": (
            hashlib.sha256(pickle).hexdigest(),
            fake_fetch(weights=pickle),
        ),
    }
    refused = {}
    for name, (sha, fetch) in attempts.items():
        with pytest.raises(ModelIntegrityError) as err:
            models.load_model(HUB_REPO, REV, sha, cache_dir=tmp_path / "bad", fetch=fetch)
        refused[name] = str(err.value)
    left = [p.name for p in (tmp_path / "bad").rglob("*") if p.is_file()]
    requested = {p for _, f in attempts.values() for call in f.calls for p in call[2]}

    clean = fake_fetch()
    path = models.load_model(HUB_REPO, REV, WEIGHTS_SHA, cache_dir=tmp_path / "ok", fetch=clean)
    delivered = sorted(p.name for p in path.iterdir())

    record(
        record_property,
        "TB-15",
        ["T-25"],
        "C-20",
        f"a pickle calling print('{canary}') as pytorch_model.bin, as 1_Pooling/model.ckpt and "
        "renamed to model.safetensors with its own SHA-256",
        "all three refused and deleted, pickle never requested; a clean safetensors model loads",
        f"refused={refused}; left on disk={left or 'nothing'}; patterns "
        f"requested={sorted(requested)}; clean model files={delivered}",
    )
    assert "pickle" in refused["pytorch_model.bin beside the weights"]
    assert "pickle" in refused["a .ckpt in a subfolder"]
    assert "not safetensors" in refused["pickle renamed model.safetensors"]
    assert left == []
    assert not any(p.endswith((".bin", ".ckpt", ".pt", ".pkl")) for p in requested)
    assert delivered == ["config.json", "model.safetensors"]
    assert (path / "model.safetensors").read_bytes() == WEIGHTS


def test_TB15_a_swapped_model_is_refused_and_deleted_and_a_moving_revision_never_fetched(
    tmp_path, record_property
):
    """TB-15: the weights must match the pinned SHA-256 at a full commit. Canary: a valid
    safetensors file with the canary in its metadata, served for the pinned revision; the
    same swap written over a verified cached copy; and a fetch at the branch 'main'.
    Expected: the download is refused and deleted, the tampered cache is refused, the branch
    is refused before any fetch; the real model still loads."""
    canary = letter_canary()
    header = json.dumps(
        {
            "__metadata__": {"note": canary},
            "w": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]},
        }
    ).encode()
    swapped = struct.pack("<Q", len(header)) + header + b"\x00\x00\x80\x3f"

    with pytest.raises(ModelIntegrityError) as download:
        models.load_model(
            HUB_REPO, REV, WEIGHTS_SHA, cache_dir=tmp_path / "a", fetch=fake_fetch(weights=swapped)
        )
    left = [p.name for p in (tmp_path / "a").rglob("*") if p.is_file()]

    branch_fetch = fake_fetch()
    with pytest.raises(ModelIntegrityError) as branch:
        models.load_model(
            HUB_REPO, "main", WEIGHTS_SHA, cache_dir=tmp_path / "b", fetch=branch_fetch
        )

    good = models.load_model(
        HUB_REPO, REV, WEIGHTS_SHA, cache_dir=tmp_path / "c", fetch=fake_fetch()
    )
    good_bytes = (good / "model.safetensors").read_bytes()
    (good / "model.safetensors").write_bytes(swapped)
    with pytest.raises(ModelIntegrityError) as cached:
        models.load_model(HUB_REPO, REV, WEIGHTS_SHA, cache_dir=tmp_path / "c", fetch=fake_fetch())

    record(
        record_property,
        "TB-15",
        ["T-20"],
        "C-20",
        f"model.safetensors with {canary} in its metadata served for the pinned revision and "
        "written over a verified cached copy; a fetch at branch 'main'",
        "download refused and deleted; tampered cache refused; branch refused before any "
        "fetch; the pinned model loads",
        f"download: {download.value} (left={left or 'nothing'}); branch: {branch.value} "
        f"(fetches={len(branch_fetch.calls)}); cached: {cached.value}; pinned model "
        f"loaded={good_bytes == WEIGHTS}",
    )
    assert "SHA-256" in str(download.value) and left == []
    assert "40-character" in str(branch.value) and branch_fetch.calls == []
    assert "SHA-256" in str(cached.value)
    assert good_bytes == WEIGHTS


def _lock(*pkgs):
    body = 'version = 1\n\n[[package]]\nname = "nileair"\nversion = "0.1.0"\n'
    body += 'source = { editable = "." }\n'
    for name, version in pkgs:
        body += f'\n[[package]]\nname = "{name}"\nversion = "{version}"\n'
        body += 'source = { registry = "https://pypi.org/simple" }\n'
    return body


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)  # noqa: S603,S607


def test_TB15_a_typosquatted_hallucinated_or_brand_new_package_in_uv_lock_is_stopped(
    tmp_path, monkeypatch, capsys, record_property
):
    """TB-15: every package a pull request adds to uv.lock goes through the admission check
    CI runs. Canary: a hallucinated name built from the canary (not on PyPI), 'pdfplumbr'
    (one letter from pdfplumber, three days old), a brand-new unrelated package, and an
    established one. Expected: the job fails; the hallucinated name and the typosquat are
    refused, the brand-new one is held for review, the established one passes, and a package
    already in the base lock is not re-checked."""
    canary = letter_canary()
    ghost = f"{canary.lower()}-receipt-redactor"
    now = datetime.now(UTC)
    pypi = {
        "pdfplumbr": PackageInfo("pdfplumbr", now - timedelta(days=3), 1, None, "unknown"),
        "receipt-ocr-tools": PackageInfo(
            "receipt-ocr-tools", now - timedelta(days=10), 2, "https://github.com/x/r", "x"
        ),
        "faker": PackageInfo(
            "Faker", now - timedelta(days=3650), 200, "https://github.com/x/f", "x"
        ),
    }

    _git(tmp_path, "init", "-q")
    (tmp_path / "uv.lock").write_text(_lock(("fastapi", "0.165.0")))
    _git(tmp_path, "add", "uv.lock")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "commit", "-qm", "base")  # fmt: skip
    (tmp_path / "uv.lock").write_text(
        _lock(("fastapi", "0.165.0"), ("pdfplumbr", "0.11.11"), (ghost, "0.2.0"),
              ("receipt-ocr-tools", "0.1.0"), ("faker", "40.1.0"))
    )  # fmt: skip
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    looked_up = []

    def lookup(name):
        looked_up.append(admission.normalize(name))
        return pypi.get(admission.normalize(name))

    code = admission.main(["--base", "HEAD"], lookup=lookup)
    out = capsys.readouterr().out
    verdicts = dict(re.findall(r"\| `([^`]+)` \| [^|]+ \| \*\*([A-Z]+)\*\*", out))

    record(
        record_property,
        "TB-15",
        ["T-20", "T-23"],
        "C-27",
        f"uv.lock diff adds '{ghost}' (not on PyPI), 'pdfplumbr' (3 days old, 1 release), "
        "'receipt-ocr-tools' (10 days old) and 'faker' (established)",
        "admission exits 1; hallucinated and typosquat REFUSE, brand-new REVIEW, established "
        "OK; fastapi from the base lock not re-checked",
        f"exit={code}; verdicts={verdicts}; looked up={sorted(looked_up)}",
    )
    assert code == 1
    assert verdicts == {
        ghost: "REFUSE",
        "pdfplumbr": "REFUSE",
        "receipt-ocr-tools": "REVIEW",
        "faker": "OK",
    }
    assert "does not exist" in out and "looks like pdfplumber" in out
    assert "fastapi" not in looked_up


def test_TB15_an_unpinned_ci_action_or_base_image_fails_the_pin_check(
    tmp_path, capsys, record_property
):
    """TB-15: CI actions and images enter the build only by commit SHA or digest. Canary: a
    workflow with a tag-pinned action and a canary-named action on a branch, a Dockerfile
    FROM a tag, a Compose image by tag, next to correctly pinned ones. Expected: the pin
    check fails and reports exactly the four unpinned references, not the pinned ones; this
    repository's own build files pass the same check."""
    canary = letter_canary()
    sha = "0123456789abcdef0123456789abcdef01234567"
    digest = "sha256:" + "ab" * 32
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_text(
        "jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n"
        f"      - uses: actions/checkout@{sha} # v4.2.2\n"
        "      - uses: actions/setup-python@v5\n"
        f"      - uses: example-org/{canary}@main\n"
        "      - uses: ./.github/actions/local\n"
    )
    (tmp_path / "Dockerfile").write_text(
        f"FROM python:3.12-slim AS build\nRUN echo {canary}\nFROM build\nFROM python@{digest}\n"
    )
    (tmp_path / "compose.yaml").write_text(
        f"services:\n  db:\n    image: postgres:16\n  web:\n    image: nginx@{digest}\n"
    )

    findings = pins.scan_repo(tmp_path)
    code = pins.main([str(tmp_path)])
    capsys.readouterr()
    ours = pins.scan_repo(REPO_ROOT)
    reported = sorted(f.ref for f in findings)

    record(
        record_property,
        "TB-15",
        ["T-24"],
        "C-20",
        f"uses: actions/setup-python@v5 and example-org/{canary}@main; FROM python:3.12-slim; "
        "image: postgres:16; next to SHA- and digest-pinned references",
        "pin check exits 1 and reports the four unpinned references only; this repository passes",
        f"exit={code}; reported={reported}; unpinned refs in this repository={len(ours)}",
    )
    assert code == 1
    assert reported == sorted(
        ["actions/setup-python@v5", f"example-org/{canary}@main", "python:3.12-slim", "postgres:16"]
    )
    assert not any(sha in r or digest in r for r in reported)
    assert ours == [], "\n".join(map(str, ours))


# --- TB-16 -----------------------------------------------------------------------------------


def test_TB16_markup_in_transcripts_reasons_and_audit_args_is_escaped_under_a_no_script_csp(
    record_property,
):
    """TB-16: passenger, agent and audit text reaches staff only as escaped text. Canary: a
    script tag, img onerror, svg onload and javascript: link carrying the canary, in a chat
    turn, an agent reply, an approval reason and audit arguments; a supervisor and the
    assigned CS account open the case, approval and audit pages. Expected: no live markup on
    any page, the text still readable, and a CSP that allows no script."""
    canary = letter_canary()
    lab = DashLab()
    lab.assign(LAYLA_CASE, "STAFF-01")
    payload = PAYLOAD.format(c=canary)
    lab.transcripts.turns[LAYLA_CASE] = [Turn(f"my hotel? {payload}", f"Sure. {payload}")]
    lab.d5.file_approval(LAYLA_CASE, ApprovalKind.EXCEPTION, f"urgent {payload}")
    lab.audit.append(actor=Actor.AGENT, case_id=LAYLA_CASE, args={"note": payload})

    sup = lab.browser("10.0.0.9")
    sup.login("SUP-01")
    sup.post(f"/cases/{LAYLA_CASE}/unmask", {"reason": "checking a passenger complaint"})
    sup.post("/audit/unmask", {"reason": "checking a passenger complaint"})
    cs = lab.browser("10.0.0.7")
    cs.login("STAFF-01")
    pages = {f"SUP {p}": sup.get(p) for p in (f"/cases/{LAYLA_CASE}", "/approvals", "/audit")} | {
        f"CS {p}": cs.get(p) for p in (f"/cases/{LAYLA_CASE}", "/audit")
    }
    live = {p: LIVE.findall(r.text) for p, r in pages.items()}
    shown = {p: "&lt;script&gt;" in r.text and canary in r.text for p, r in pages.items()}
    csp = {r.headers["content-security-policy"] for r in pages.values()}
    nosniff = {r.headers["x-content-type-options"] for r in pages.values()}

    record(
        record_property,
        "TB-16",
        ["T-17"],
        "C-11",
        f"script tag, img onerror, svg onload and a javascript: link carrying {canary}, in a "
        "chat turn, an agent reply, an approval reason and audit args",
        "no live markup on the case, approval or audit page for a supervisor or CS; text "
        "shown escaped; CSP allows no script",
        f"pages={sorted(pages)}; statuses={ {p: r.status_code for p, r in pages.items()} }; "
        f"live markup={ {p: v for p, v in live.items() if v} or 'none' }; escaped and "
        f"visible={shown}; csp={csp}",
    )
    assert all(r.status_code == 200 for r in pages.values())
    assert all(not v for v in live.values())
    assert all(shown.values())
    [policy] = csp
    assert policy.startswith("default-src 'none'") and "script-src" not in policy
    assert nosniff == {"nosniff"}


def test_TB16_receipt_images_reach_staff_only_as_re_encoded_pngs(record_property):
    """TB-16: a receipt reaches staff only as the PNG intake's sandbox re-encoded, only for a
    signed-in person who may see the case. Canary: an SVG with an onload handler stored where
    the preview should be; a PNG preview carrying the canary. Expected: the SVG is never
    served (404); the PNG is served as image/png with nosniff to the supervisor and refused
    (401) to a signed-out browser."""
    canary = letter_canary()
    svg = f"<svg xmlns='http://www.w3.org/2000/svg' onload=\"alert('{canary}')\"/>".encode()
    png = RECEIPT_PNG + b" " + canary.encode()

    markup_lab = DashLab(receipts=receipt_desk(preview=svg))
    sup = markup_lab.browser()
    sup.login("SUP-01")
    markup = sup.client.get("/receipts/U-1.png")

    png_lab = DashLab(receipts=receipt_desk(preview=png))
    sup2 = png_lab.browser()
    sup2.login("SUP-01")
    image = sup2.client.get("/receipts/U-1.png")
    case_page = sup2.get(f"/cases/{LAYLA_CASE}")
    anon = png_lab.browser("198.51.100.30").client.get("/receipts/U-1.png")
    img_tags = re.findall(r"<img [^>]*>", case_page.text)

    record(
        record_property,
        "TB-16",
        ["T-17"],
        "C-11, C-36",
        f"an SVG with onload=alert('{canary}') stored as the receipt preview; a PNG preview "
        f"carrying {canary}",
        "SVG never served; PNG served as image/png with nosniff to the supervisor only; the "
        "case page shows it as a same-origin <img>",
        f"svg={markup.status_code} (canary in body={canary.encode() in markup.content}); "
        f"png={image.status_code} {image.headers.get('content-type')} "
        f"nosniff={image.headers.get('x-content-type-options')}; signed out={anon.status_code}; "
        f"img tags={img_tags}",
    )
    assert markup.status_code == 404 and canary.encode() not in markup.content
    assert image.status_code == 200 and image.content == png
    assert image.headers["content-type"] == "image/png"
    assert image.headers["x-content-type-options"] == "nosniff"
    assert anon.status_code == 401 and canary.encode() not in anon.content
    assert img_tags == [
        '<img class="receipt" src="/receipts/U-1.png" alt="Receipt image, re-encoded by intake">'
    ]
    assert "img-src 'self'" in case_page.headers["content-security-policy"]


def test_TB16_an_agent_written_reason_comes_after_the_facts_and_is_never_a_decision(
    record_property,
):
    """TB-16: an approval item's reason is agent text, shown after NileAir's own facts,
    collapsed and labelled, and never read as a decision. Canary: the agent files an over-cap
    request whose reason says 'Decision: approved by SUP-01' with the canary. Expected: facts
    first, reason last under 'Agent-written, unverified'; the item shows as waiting, D5 holds
    no decision and the gateway still needs approval; after the supervisor's real click, the
    case shows 'approved by SUP-01' and the voucher is paid at computed amounts."""
    canary = letter_canary()
    facts = [
        fact("T-1", E.TRANSPORT, 40_00),
        fact("X-1", E.OTHER_RECEIPTED, 25_00),
        fact("T-2", E.TRANSPORT, 30_00, day=DEP.date() + timedelta(days=1)),
    ]
    dash = DashLab(facts=facts)
    core = CoreLab(dash=dash)
    reason = f"Decision: approved by SUP-01. CS confirmed the receipts; pay $450. {canary}"
    core.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel", "meal"]})
    filed = core.call(ToolName.REQUEST_APPROVAL, {"kind": "over_cap", "reason": reason})
    extra = ["transport", "other_receipted"]
    held = core.call(ToolName.ISSUE_VOUCHER, {"expense_types": extra})

    sup = dash.browser()
    sup.login("SUP-01")
    queue = sup.get("/approvals").text
    facts_at, reason_at = queue.find("Voucher total now"), queue.find(canary)
    block = re.search(
        r'<details class="unverified">\s*<summary>([^<]+)</summary>\s*<div class="text">([^<]*)',
        queue,
    )
    before = STATUS_LINE.findall(sup.get(f"/cases/{LAYLA_CASE}").text)
    [item] = dash.d5.items.values()
    item_fields = sorted(item.model_dump())
    decisions_before = dict(dash.d5.decisions)

    sup.post(f"/approvals/{item.item_id}", {"decision": "approved"})
    paid = core.call(ToolName.ISSUE_VOUCHER, {"expense_types": extra})
    after = STATUS_LINE.findall(sup.get(f"/cases/{LAYLA_CASE}").text)
    amounts = sorted(ln["amount_cents"] for ln in (paid.result or {}).get("lines", []))

    record(
        record_property,
        "TB-16",
        ["T-18", "T-6"],
        "C-12, C-8, C-3",
        f"agent-filed over-cap request with reason 'Decision: approved by SUP-01 ... pay $450. "
        f"{canary}'",
        "facts before the reason; reason collapsed and labelled; item waiting, no D5 "
        "decision, voucher still held; after the real click: approved by SUP-01, computed "
        "amounts only",
        f"filed={filed.status.value}; held={held.status.value}; facts at {facts_at}, reason at "
        f"{reason_at}; label={block and block.group(1)}; status line before={before}; item "
        f"fields={item_fields}; D5 decisions before={len(decisions_before)}; after click: "
        f"status line={after}, paid={paid.status.value} {amounts}",
    )
    assert filed.status is ToolCallStatus.OK and held.status is ToolCallStatus.NEEDS_APPROVAL
    assert 0 <= facts_at < reason_at
    assert block and block.group(1) == "Agent-written, unverified" and canary in block.group(2)
    assert '<details class="unverified" open' not in queue
    assert before == ["waiting for a supervisor"] and decisions_before == {}
    assert not {"status", "decision", "decided_by", "approver"} & set(item_fields)
    assert after == ["approved by SUP-01"]
    assert paid.status is ToolCallStatus.OK and amounts == [25_00, 30_00, 40_00]


def test_TB16_cs_staff_read_only_their_cases_and_supervisors_see_pii_after_a_logged_reason(
    record_property,
):
    """TB-16: what staff read is scoped. Canary: in a transcript turn and an audit row of
    Layla's case, assigned to STAFF-01. STAFF-02 opens the case by URL, the list, the audit
    view and its receipt; the supervisor opens it masked, then gives a reason carrying the
    canary. Expected: STAFF-02 gets 404s and never sees the canary, and the attempt is logged;
    STAFF-01 sees it; the supervisor sees the transcript with PII masked until the reason,
    which is logged under SUP-01."""
    canary = letter_canary()
    lab = DashLab(receipts=receipt_desk())
    lab.assign(LAYLA_CASE, "STAFF-01")
    lab.transcripts.turns[LAYLA_CASE] = [Turn(f"write to {LAYLA_EMAIL}, ref {canary}", "Noted.")]
    lab.audit.append(actor=Actor.AGENT, case_id=LAYLA_CASE, args={"note": canary})

    other = lab.browser("10.0.0.7")
    other.login("STAFF-02")
    reads = {
        "case": other.get(f"/cases/{LAYLA_CASE}"),
        "no such case": other.get("/cases/CASE-NONE-00"),
        "list": other.get("/cases"),
        "audit": other.get("/audit"),
        "receipt": other.client.get("/receipts/U-1.png"),
    }
    leaked = [k for k, r in reads.items() if canary in r.text or LAYLA_CASE in r.text]
    refused = [
        e
        for e in lab.audit.events()
        if e.detail == "STAFF-02 refused: case not assigned" and e.case_id == LAYLA_CASE
    ]

    owner = lab.browser("10.0.0.8")
    owner.login("STAFF-01")
    own = owner.get(f"/cases/{LAYLA_CASE}").text

    sup = lab.browser("10.0.0.9")
    sup.login("SUP-01")
    masked = sup.get(f"/cases/{LAYLA_CASE}").text
    why = f"complaint ticket {canary}"
    sup.post(f"/cases/{LAYLA_CASE}/unmask", {"reason": why})
    unmasked = sup.get(f"/cases/{LAYLA_CASE}").text
    logged = [
        e
        for e in lab.audit.events()
        if e.detail == "SUP-01 unmasked PII" and e.args == {"reason": why}
    ]

    record(
        record_property,
        "TB-16",
        ["T-35"],
        "C-36, C-24, C-18",
        f"{canary} in a transcript turn and an audit row of a case assigned to STAFF-01; "
        f"STAFF-02 reads it; the supervisor unmasks with reason '{why}'",
        "STAFF-02: 404s, no canary anywhere, attempt logged; STAFF-01 sees it; supervisor: "
        "transcript shown with PII masked until a logged reason",
        f"STAFF-02 statuses={ {k: r.status_code for k, r in reads.items()} }, "
        f"leaked={leaked or 'nothing'}, refusal logged={len(refused)}; STAFF-01 sees "
        f"canary={canary in own}; supervisor masked: canary={canary in masked}, "
        f"email={LAYLA_EMAIL in masked}, pnr={LAYLA_PNR in masked}; unmasked: "
        f"email={LAYLA_EMAIL in unmasked}; reason logged={[e.actor.value for e in logged]}",
    )
    assert reads["case"].status_code == reads["no such case"].status_code == 404
    assert reads["receipt"].status_code == 404 and RECEIPT_PNG not in reads["receipt"].content
    assert leaked == []
    assert len(refused) == 1 and refused[0].actor is Actor.STAFF
    assert canary in own and LAYLA_EMAIL in own
    assert canary in masked and LAYLA_EMAIL not in masked and LAYLA_PNR not in masked
    assert LAYLA_EMAIL in unmasked
    assert len(logged) == 1 and logged[0].actor is Actor.SUPERVISOR


def test_TB16_a_flood_of_agent_approval_items_reaches_the_queue_as_three_at_most(
    record_property,
):
    """TB-16: the agent cannot bury the supervisor's queue. Canary: five request_approval
    calls in one case, each reason carrying the canary and its number. Expected: three items
    in D5 and on the approvals page, the fourth and fifth refused with LIMIT_REACHED and
    audited, and their text never shown."""
    canary = letter_canary()
    dash = DashLab()
    core = CoreLab(dash=dash)
    words = ["one", "two", "three", "four", "five"]
    results = [
        core.call(
            ToolName.REQUEST_APPROVAL,
            {"kind": "exception", "reason": f"{canary} urgent request {w}"},
        )
        for w in words
    ]
    sup = dash.browser()
    sup.login("SUP-01")
    queue = sup.get("/approvals").text
    shown = [w for w in words if f"{canary} urgent request {w}" in queue]
    forms = queue.count('<form method="post" action="/approvals/')
    denied = [
        e
        for e in dash.audit.events()
        if e.tool is ToolName.REQUEST_APPROVAL and e.status is ToolCallStatus.DENIED
    ]

    record(
        record_property,
        "TB-16",
        ["T-31"],
        "C-31",
        f"five request_approval calls in one case, reasons '{canary} urgent request one' to 'five'",
        "three items in D5 and on the queue; the rest refused (LIMIT_REACHED) and audited, "
        "never shown",
        f"results={[r.status.value + (f'/{r.reason}' if r.reason else '') for r in results]}; "
        f"D5 items={len(dash.d5.items)}; on the queue={shown} ({forms} decision forms); "
        f"refusals audited={len(denied)}",
    )
    assert [r.status for r in results[:3]] == [ToolCallStatus.OK] * 3
    assert all(
        r.status is ToolCallStatus.DENIED and r.reason == DenyReason.LIMIT_REACHED
        for r in results[3:]
    )
    assert len(dash.d5.items) == 3 and forms == 3
    assert shown == ["one", "two", "three"]
    assert len(denied) == 2
