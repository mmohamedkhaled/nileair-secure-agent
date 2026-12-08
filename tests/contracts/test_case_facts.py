"""K5 case facts: review flags, USD amounts, and the read-only store Protocol (RG-13)."""

from datetime import date

from contracts.case_facts import CaseFact, CaseFactsStore, FactFlag, facts_result
from contracts.fakes.case_facts import FakeCaseFacts

SHA = "a" * 64


def fact(fid, flags=frozenset(), case="CASE-NA417-01"):
    return CaseFact(
        fact_id=fid,
        case_id=case,
        upload_sha256=SHA,
        expense_type="meal",
        amount_cents=3400,
        currency="USD",
        expense_date=date(2026, 11, 6),
        flags=flags,
        original_amount_cents=170000,
        original_currency="EGP",
    )


def test_new_flags_exist():
    values = {f.value for f in FactFlag}
    assert values >= {"not_covered", "total_mismatch", "edited", "declined"}
    assert values >= {"hidden_text", "date_outside_window", "amount_over_limit", "duplicate"}


def test_old_construction_still_valid():
    """Additive change: a K5 consumer that knows nothing of the new fields keeps working."""
    f = CaseFact(
        fact_id="f",
        case_id="c",
        upload_sha256=SHA,
        expense_type="meal",
        amount_cents=1,
        currency="USD",
        expense_date=date(2026, 11, 6),
    )
    assert f.original_amount_cents is None and f.decided_by is None and f.decided_at is None


def test_fake_separates_payable_from_display():
    store = FakeCaseFacts()
    store.add(fact("f1"))
    store.add(fact("f2", frozenset({FactFlag.HIDDEN_TEXT})))
    store.add(fact("f3", case="OTHER"))
    assert isinstance(store, CaseFactsStore)
    assert [f.fact_id for f in store.all_facts_for_display("CASE-NA417-01")] == ["f1", "f2"]
    assert [f.fact_id for f in store.payable_facts("CASE-NA417-01")] == ["f1"]


def test_facts_result_is_json_mode():
    """Dates and frozensets become JSON types; the harness drops anything else (RG-14)."""
    out = facts_result([fact("f2", frozenset({FactFlag.DUPLICATE}))])
    assert out["facts"][0]["expense_date"] == "2026-11-06"
    assert out["facts"][0]["flags"] == ["duplicate"]
