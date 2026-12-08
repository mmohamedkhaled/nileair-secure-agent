"""The web app's K3 adapters against the real K3 signatures (Mansour's R-M6)."""

from contracts.core_services import VoucherKind, VoucherLine
from contracts.tool_calls import ExpenseType
from webapp.core_adapters import CoreServicesConfirmations, CoreServicesLedger


class Core:
    def __init__(self):
        self.calls = []

    def record_rebook_confirmation(self, case_id, flight_id, session_id):
        self.calls.append((case_id, flight_id, session_id))

    def list_vouchers(self, case_id):
        return [VoucherLine(voucher_id="V-ABCDEFGHJK", kind=VoucherKind.PARTNER_MEAL,
                            expense_type=ExpenseType.MEAL, amount_cents=1500)]  # fmt: skip


def test_a_confirmation_carries_the_session_that_clicked():
    """R-M6(a): the real K3 needs the session, or every confirmation fails (RQ-26)."""
    core = Core()
    CoreServicesConfirmations(core).record("CASE-NA417-01", "NA419-20261128", "sess-1")
    assert core.calls == [("CASE-NA417-01", "NA419-20261128", "sess-1")]


def test_the_entitlement_panel_reads_the_real_ledger():
    """R-M6(b): the panel shows K3's vouchers, not a fake ledger."""
    lines = CoreServicesLedger(Core()).vouchers_for("CASE-NA417-01")
    assert [line.amount_cents for line in lines] == [1500]
