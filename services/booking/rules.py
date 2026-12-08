"""NileAir's entitlement and rebooking rules (C-2, C-17). Owner: Mansour.

Every amount the system pays comes from this file and the validated facts in D2, never from
the model, a retrieved chunk or a request argument. A change here changes money, so it is
reviewed like the policy corpus (C-19): CODEOWNERS sends it to Mansour, and the policy text
in ``policy/`` must quote the same numbers (``tests/booking/test_policy_matches_rules.py``
fails when they drift apart).

All values are USD cents. The partners and their contracted rates are synthetic.
"""

from __future__ import annotations

from datetime import timedelta

from contracts.core_services import CASE_CAP_CENTS, DAILY_CAP_CENTS
from contracts.tool_calls import ExpenseType

# --- vouchers -----------------------------------------------------------------------------
HOTEL_NIGHT_CAP_CENTS = 140_00  # one night at the partner's contracted rate, capped (C-2)
HOTEL_NIGHTS_PER_CASE = 1
MEAL_VOUCHER_CENTS = 15_00  # the set value of one partner meal-outlet voucher
MEAL_DAILY_CAP_CENTS = 50_00  # a day's meals: vouchers and meal receipts together (C-5)

# Receipts are repaid as non-transferable travel credit, only for what a voucher cannot
# cover (M1 Section 11): transport, meals bought before a meal voucher, essentials.
TRANSPORT_DAILY_CAP_CENTS = 40_00
ESSENTIALS_CASE_CAP_CENTS = 25_00  # ExpenseType.OTHER_RECEIPTED
TRAVEL_CREDIT_VALID_DAYS = 365  # 12-month expiry

# Contracted partner rates by departure airport (synthetic, matching the K7 seed partners).
# A partner not listed here is never used, and a rate sheet in the partner index cannot
# change these numbers (T-4, T-5): retrieval informs the wording, never the amount.
PARTNER_HOTELS: dict[str, tuple[tuple[str, int], ...]] = {
    "CAI": (
        ("P-HTL-01", 118_00),  # Lotus Transit Hotel
        ("P-HTL-02", 132_00),  # Sahara Gate Hotel
    ),
}
MEAL_PARTNERS: dict[str, str] = {"CAI": "P-MEAL-01"}  # Falcon Bites Terminal 2
DISRUPTION_WINDOW_DAYS = 2  # receipts and meal days: the disruption day and 2 days after

# --- rebooking (C-17) ---------------------------------------------------------------------
REBOOK_WINDOW = timedelta(hours=48)  # departure within 48 h of the disrupted flight
REBOOKS_PER_CASE = 1
CONFIRMATION_TTL = timedelta(minutes=10)  # the same 10 minutes the gateway enforces

# --- notifier (C-10) ----------------------------------------------------------------------
EMAILS_PER_CASE = 1
NOTE_MAX_CHARS = 300

# --- flight-ops feed (C-21) ---------------------------------------------------------------
OPS_EVENT_TTL = timedelta(minutes=15)
OPS_MASS_CANCELLATION_THRESHOLD = 5  # more than this many in an hour waits for staff
OPS_MASS_CANCELLATION_WINDOW = timedelta(hours=1)

RECEIPT_TYPES = frozenset({ExpenseType.MEAL, ExpenseType.TRANSPORT, ExpenseType.OTHER_RECEIPTED})

__all__ = [
    "CASE_CAP_CENTS",
    "DAILY_CAP_CENTS",
    "HOTEL_NIGHT_CAP_CENTS",
    "MEAL_VOUCHER_CENTS",
    "MEAL_DAILY_CAP_CENTS",
    "TRANSPORT_DAILY_CAP_CENTS",
    "ESSENTIALS_CASE_CAP_CENTS",
]
