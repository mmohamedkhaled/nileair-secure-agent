"""Coverage guard: every threat and every trust boundary in the traceability matrix has a test.

The matrix (docs/milestone-2/NileAir_Traceability_Matrix_M2.xlsx) lists each threat with
the trust boundaries it crosses. This test fails when:
- a trust boundary named in the matrix has no test in tests/boundaries; or
- a threat has no test at all. A threat counts as tested if there is a
  tests/verification/test_Tnn_*.py file, a boundary test that names it, or an existing test
  file that the matrix's own "Verification test" column points to.

Boundary tests are found by reading their ``record(record_property, "TB-n", ["T-n", ...],
...)`` calls (see evidence.py), so the boundary and threat arguments must stay literals.

The workbook is read with the standard library: an .xlsx file is a zip of XML parts.
"""

import ast
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
MATRIX = ROOT / "docs" / "milestone-2" / "NileAir_Traceability_Matrix_M2.xlsx"
SHEET = "Traceability Matrix"
NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
THREAT = re.compile(r"\bT-(\d+)\b")
BOUNDARY = re.compile(r"\bTB-?(\d+[a-c]?)\b")


def _xml(raw: bytes) -> ElementTree.Element:
    # The workbook is a reviewed file in this repository, not outside input.
    return ElementTree.fromstring(raw)  # noqa: S314


def _sheet_rows(path: Path, name: str) -> list[list[str]]:
    """The rows of one sheet as lists of cell text (empty cells as "")."""
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = _xml(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
        book = _xml(z.read("xl/workbook.xml"))
        rels = _xml(z.read("xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in rels.findall("rel:Relationship", NS)}
        rid = next(
            s.get(f"{{{NS['r']}}}id")
            for s in book.find("m:sheets", NS).findall("m:sheet", NS)
            if s.get("name") == name
        )
        target = targets[rid].lstrip("/")
        sheet = _xml(z.read(target if target.startswith("xl/") else f"xl/{target}"))
    rows = []
    for row in sheet.iter(f"{{{NS['m']}}}row"):
        cells: dict[int, str] = {}
        for c in row.findall("m:c", NS):
            col = _column(c.get("r", "A1"))
            v = c.find("m:v", NS)
            if c.get("t") == "s" and v is not None:
                cells[col] = shared[int(v.text)]
            elif c.get("t") == "inlineStr":
                cells[col] = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
            elif v is not None:
                cells[col] = v.text or ""
        rows.append([cells.get(i, "") for i in range(max(cells, default=-1) + 1)])
    return rows


def _column(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref).group()
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def matrix() -> dict[str, dict]:
    """Threat ID -> its boundaries and the test files its "Verification test" cell names."""
    rows = _sheet_rows(MATRIX, SHEET)
    head = rows[0]
    t_col, b_col = head.index("Threat ID"), head.index("Trust boundaries")
    v_col = next(i for i, h in enumerate(head) if h.startswith("Verification test"))
    out: dict[str, dict] = {}
    for r in rows[1:]:
        cell = r[t_col] if len(r) > t_col else ""
        if not THREAT.fullmatch(cell.strip()):
            continue
        entry = out.setdefault(cell.strip(), {"boundaries": set(), "tests": set()})
        if len(r) > b_col:
            entry["boundaries"] |= {f"TB-{b}" for b in BOUNDARY.findall(r[b_col])}
        if len(r) > v_col:
            entry["tests"] |= set(re.findall(r"tests/[\w/.-]+\.py", r[v_col]))
    return out


def boundary_records() -> dict[str, set[str]]:
    """Boundary -> threats named by the ``record`` calls in tests/boundaries."""
    found: dict[str, set[str]] = {}
    for path in sorted((ROOT / "tests" / "boundaries").glob("test_*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "record"):
                continue
            if len(node.args) < 3:
                continue
            boundary, threats = node.args[1], node.args[2]
            if not (isinstance(boundary, ast.Constant) and isinstance(boundary.value, str)):
                continue
            names = (
                [e.value for e in threats.elts if isinstance(e, ast.Constant)]
                if isinstance(threats, ast.List | ast.Tuple)
                else []
            )
            found.setdefault(boundary.value, set()).update(names)
    return found


def verification_threats() -> set[str]:
    out = set()
    for path in (ROOT / "tests" / "verification").glob("test_T*.py"):
        m = re.match(r"test_T0*(\d+)_", path.name)
        if m:
            out.add(f"T-{m.group(1)}")
    return out


def test_the_matrix_is_readable():
    threats = matrix()
    assert len(threats) >= 30 and "T-1" in threats and "T-37" in threats
    assert any(t["boundaries"] for t in threats.values())


def test_every_trust_boundary_in_the_matrix_has_a_boundary_test(record_property):
    needed = set().union(*(t["boundaries"] for t in matrix().values()))
    tested = set(boundary_records())
    missing = sorted(needed - tested, key=lambda b: (int(re.sub(r"\D", "", b)), b))
    record_property("threat", "coverage guard: trust boundaries")
    record_property("controls", "-")
    record_property("canary", "every TB-n in the matrix's Trust boundaries column")
    record_property("expected", "a test in tests/boundaries records each one")
    record_property("observed", f"needed={len(needed)}; tested={len(needed & tested)}; "
                                f"missing={missing or 'none'}")  # fmt: skip
    assert missing == [], f"no boundary test for {missing}"


def test_every_threat_in_the_matrix_has_a_test(record_property):
    threats = matrix()
    by_boundary = set().union(*boundary_records().values()) if boundary_records() else set()
    by_file = verification_threats()
    missing, via = [], {}
    for tid, info in threats.items():
        listed = {p for p in info["tests"] if (ROOT / p.split("::")[0]).is_file()}
        if tid in by_file:
            via[tid] = "verification"
        elif tid in by_boundary:
            via[tid] = "boundary"
        elif listed:
            via[tid] = "matrix-listed test"
        else:
            missing.append(tid)
    record_property("threat", "coverage guard: threats")
    record_property("controls", "-")
    record_property("canary", "every T-n in the matrix")
    record_property("expected", "a verification test, a boundary test, or a listed test file")
    record_property("observed", f"threats={len(threats)}; missing={missing or 'none'}; "
                                f"by kind={sorted(set(via.values()))}")  # fmt: skip
    assert missing == [], f"no test for {missing}"


def documented_threats() -> set[str]:
    """Threats added in M2 write-ups but not yet in the matrix, e.g. "**T-38 Audit-table ..."."""
    found = set()
    for path in (ROOT / "docs" / "milestone-2").glob("*.md"):
        found |= {f"T-{n}" for n in re.findall(r"\*\*T-(\d+) ", path.read_text(encoding="utf-8"))}
    return found


def test_boundary_tests_name_only_threats_and_boundaries_the_matrix_knows():
    threats = {**matrix(), **{t: {} for t in documented_threats()}}
    known_boundaries = set().union(*(t["boundaries"] for t in matrix().values()))
    for boundary, names in boundary_records().items():
        assert boundary in known_boundaries, f"{boundary} is not in the matrix"
        assert names <= set(threats), f"{boundary} names unknown threats {names - set(threats)}"
