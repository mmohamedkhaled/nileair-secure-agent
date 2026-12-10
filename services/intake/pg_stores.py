"""D1 and D2 in Postgres: uploads, raw files, previews and case facts (K5). Owner: Ganna.

Same methods as the in-memory stores (``intake.store`` and ``intake.facts_store``), on the
tables of ``services/intake/sql/001_d1_d2.sql``. What an instance may do depends on the role
it connects as: svc_intake writes everything; svc_gateway and svc_booking read facts only;
svc_staff reads the queue and previews, adds fact versions, and cannot read a raw upload.

Facts are never rewritten: ``replace`` adds a version and readers use the newest, so the
history of every staff decision stays in the table (K5).
"""

from __future__ import annotations

from collections.abc import Callable

import psycopg

from contracts.case_facts import CaseFact
from intake.models import DisruptionWindow, Reason, UploadRecord, UploadStatus

Connect = Callable[[], psycopg.Connection]
PREVIEW_SUFFIX = "/preview.png"

_FACT_COLS = ("fact_id", "case_id", "upload_sha256", "expense_type", "amount_cents", "currency",
              "expense_date", "flags", "original_amount_cents", "original_currency",
              "decided_by", "decided_at")  # fmt: skip
_UPLOAD_COLS = ("upload_id", "case_id", "sha256", "kind", "size", "pages", "received_at",
                "status", "reason", "dhash", "window_start", "window_end", "fact_id",
                "sampled_for_review", "receipt_key")  # fmt: skip
_MUTABLE = ("pages", "status", "reason", "dhash", "fact_id", "sampled_for_review", "receipt_key")


def _fact_row(fact: CaseFact) -> list:
    d = fact.model_dump(mode="python")
    d["expense_type"] = fact.expense_type.value
    d["flags"] = sorted(f.value for f in fact.flags)
    return [d[c] for c in _FACT_COLS]


def _fact(row: tuple) -> CaseFact:
    d = dict(zip(_FACT_COLS, row, strict=True))
    d["flags"] = frozenset(d["flags"])
    return CaseFact(**{k: v.strip() if k.endswith("currency") and v else v for k, v in d.items()})


class PostgresCaseFactsStore:
    """K5 ``CaseFactsStore`` plus the versioning that intake and staff review use."""

    def __init__(self, connect: Connect) -> None:
        self._connect = connect

    def _insert(self, fact: CaseFact, *, first: bool) -> None:
        with self._connect() as conn, conn.transaction():
            row = conn.execute(
                "SELECT max(version) FROM d2_facts.fact_versions WHERE fact_id = %s",
                (fact.fact_id,),
            ).fetchone()
            current = row[0]
            if first and current is not None:
                raise ValueError("fact ID already used")
            if not first and current is None:
                raise KeyError(fact.fact_id)
            conn.execute(
                f"INSERT INTO d2_facts.fact_versions (version, {', '.join(_FACT_COLS)}) "  # noqa: S608 - fixed columns
                f"VALUES (%s, {', '.join(['%s'] * len(_FACT_COLS))})",
                [1 if first else current + 1, *_fact_row(fact)],
            )

    def add(self, fact: CaseFact) -> None:
        self._insert(fact, first=True)

    def replace(self, fact: CaseFact) -> None:
        """Append a new version of an existing fact."""
        self._insert(fact, first=False)

    def latest(self, fact_id: str) -> CaseFact:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {', '.join(_FACT_COLS)} FROM d2_facts.latest_facts WHERE fact_id = %s",  # noqa: S608
                (fact_id,),
            ).fetchone()
        if row is None:
            raise KeyError(fact_id)
        return _fact(row)

    def history(self, fact_id: str) -> list[CaseFact]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {', '.join(_FACT_COLS)} FROM d2_facts.fact_versions "  # noqa: S608
                "WHERE fact_id = %s ORDER BY version",
                (fact_id,),
            ).fetchall()
        return [_fact(r) for r in rows]

    def all_facts_for_display(self, case_id: str) -> list[CaseFact]:
        """Every fact of the case, newest version, in the order the facts were created."""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {', '.join('l.' + c for c in _FACT_COLS)} FROM d2_facts.latest_facts l "  # noqa: S608
                "JOIN d2_facts.fact_versions f ON f.fact_id = l.fact_id AND f.version = 1 "
                "WHERE l.case_id = %s ORDER BY f.seq",
                (case_id,),
            ).fetchall()
        return [_fact(r) for r in rows]

    def payable_facts(self, case_id: str) -> list[CaseFact]:
        """Only facts with no flag at all: the one list anything that pays may use."""
        return [f for f in self.all_facts_for_display(case_id) if not f.flags]


def _upload_row(record: UploadRecord) -> list:
    d = record.model_dump(mode="python")
    d["kind"] = record.kind.value if record.kind else None
    d["status"] = record.status.value
    d["reason"] = record.reason.value if record.reason else None
    d["dhash"] = str(record.dhash) if record.dhash is not None else None
    d["window_start"], d["window_end"] = record.window.start, record.window.end
    return [d[c] for c in _UPLOAD_COLS]


def _upload(row: tuple) -> UploadRecord:
    d = dict(zip(_UPLOAD_COLS, row, strict=True))
    d["window"] = DisruptionWindow(d.pop("window_start"), d.pop("window_end"))
    d["dhash"] = int(d["dhash"]) if d["dhash"] is not None else None
    return UploadRecord(**d)


class PostgresUploadStore:
    def __init__(self, connect: Connect) -> None:
        self._connect = connect

    def _select(self, where: str = "", params: tuple = ()) -> list[UploadRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {', '.join(_UPLOAD_COLS)} FROM d1_documents.uploads {where} ORDER BY seq",  # noqa: S608 - fixed text
                params,
            ).fetchall()
        return [_upload(r) for r in rows]

    def add(self, record: UploadRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                f"INSERT INTO d1_documents.uploads ({', '.join(_UPLOAD_COLS)}) "  # noqa: S608
                f"VALUES ({', '.join(['%s'] * len(_UPLOAD_COLS))})",
                _upload_row(record),
            )

    def get(self, upload_id: str) -> UploadRecord | None:
        found = self._select("WHERE upload_id = %s", (upload_id,))
        return found[0] if found else None

    def update(self, record: UploadRecord) -> None:
        """Write the columns that changed, and only those: staff review changes the status
        and the fact link (its role may update nothing else); intake records the rest."""
        current = self.get(record.upload_id)
        if current is None:
            raise KeyError(record.upload_id)
        new = dict(zip(_UPLOAD_COLS, _upload_row(record), strict=True))
        old = dict(zip(_UPLOAD_COLS, _upload_row(current), strict=True))
        changed = [c for c in _MUTABLE if new[c] != old[c]]
        if not changed:
            return
        with self._connect() as conn:
            conn.execute(
                f"UPDATE d1_documents.uploads SET {', '.join(f'{c} = %s' for c in changed)} "  # noqa: S608 - fixed names
                "WHERE upload_id = %s",
                [*(new[c] for c in changed), record.upload_id],
            )

    def count_for_case(self, case_id: str) -> int:
        """Uploads that count toward the case's limit: all but those the parser sandbox never
        answered, which were not the passenger's doing (R-05a)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT count(*) FROM d1_documents.uploads WHERE case_id = %s "
                "AND NOT (status = %s AND reason IS NOT DISTINCT FROM %s)",
                (case_id, UploadStatus.REJECTED.value, Reason.PARSER_UNAVAILABLE.value),
            ).fetchone()
        return row[0]

    def attempts_for_case(self, case_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT count(*) FROM d1_documents.uploads WHERE case_id = %s", (case_id,)
            ).fetchone()
        return row[0]

    def by_sha256(self, sha256: str) -> list[UploadRecord]:
        return self._select("WHERE sha256 = %s", (sha256,))

    def all(self) -> list[UploadRecord]:
        return self._select()


class PostgresRawStore:
    """Raw uploads and parser previews by key. Previews (``<upload>/preview.png``) live in
    their own table, the only one staff may read (C-11)."""

    def __init__(self, connect: Connect) -> None:
        self._connect = connect

    @staticmethod
    def _table(key: str) -> str:
        return "d1_documents.previews" if key.endswith(PREVIEW_SUFFIX) else "d1_documents.raw_files"

    def put(self, key: str, data: bytes) -> None:
        with self._connect() as conn:
            conn.execute(
                f"INSERT INTO {self._table(key)} (key, data) VALUES (%s, %s) "  # noqa: S608 - fixed tables
                "ON CONFLICT (key) DO UPDATE SET data = EXCLUDED.data",
                (key, data),
            )

    def get(self, key: str) -> bytes | None:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT data FROM {self._table(key)} WHERE key = %s",  # noqa: S608 - fixed tables
                (key,),
            ).fetchone()
        return bytes(row[0]) if row else None

    def delete(self, key: str) -> None:
        with self._connect() as conn:
            conn.execute(f"DELETE FROM {self._table(key)} WHERE key = %s", (key,))  # noqa: S608
