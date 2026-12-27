# Booking, vouchers and entitlement engine (4.3)

Owner: Mohamed Mansour. Implements K3 (`packages/contracts/core_services.py`) for the gateway (Khalil) and the web app (Khaled).

| File | What it does | Controls |
|---|---|---|
| `rules.py` | Every amount and limit: hotel cap $140 at contracted partner rates, meal voucher $15, meals $50/day, transport $40/day, essentials $25/case, rebook window 48 h, confirmation 10 min | C-2, C-19 |
| `entitlement.py` | Pure engine: expense types in, voucher lines out. No amount is ever an input | C-2 |
| `service.py` | `BookingService`, the real K3: eligibility, case states, rebooking, vouchers, the $200 case cap and the $5,000 daily cap, email through the notifier | C-2, C-3, C-13, C-17, C-10 |
| `pg_service.py` | `PostgresBookingService`: the same rules, with the state in Postgres | |
| `ops.py` | `OpsInbox`: signed, time-limited, single-use flight-ops events; more than 5 cancellations an hour wait for staff | C-21 |
| `ops_pg.py` | The inbox's state in Postgres (`sql/005_ops_inbox.sql`): the replay set, the hour's cancellations and the held events, shared by svc-booking and svc-staff (RG-45, RG-46) | C-21 |
| `notify_client.py` | HTTP client to svc-notify with the caller key | C-10 |
| `main.py` | `uvicorn booking.main:app`: `/healthz` and `POST /v1/ops-events` only | R-01 |
| `testing.py` | Layla's synthetic world, mirroring K7 fixtures v0 | |
| `sql/001_d41_d42.sql` | Postgres schema for D4.1 and D4.2, plus the daily-total view for svc-alerts (R-07) | |

Beyond K3, the dashboard uses `issue_by_staff` (same engine and caps, staff ID from the session), `ledger`, `cases`, `hand_off`, `close_case` and `preview` (what a request would pay now, without issuing it; shown on the approvals page as "if approved, total at most").

## Case states

See the K3 docstring. `record_rebook_confirmation` moves the case to `rebook_pending_confirmation` (back after 10 unused minutes); `rebook` → `rebooked`; issued vouchers → `compensated`; staff → `handed_off` → `closed`. A pending approval changes no state.

## Status

- Works and tested on its own (`tests/booking/`), and end to end with Khalil's real gateway and MCP server (`tests/booking/test_with_gateway.py`).
- **Postgres.** The running services (booking, gateway, web app and staff dashboard) use `PostgresBookingService`, so they share one set of bookings, cases and vouchers. The in-memory `BookingService` is used in tests and local demos. `tests/booking/test_service_on_postgres.py` tests the Postgres version.
- K3 is called **in process**. It is deliberately not on HTTP until there is a service identity: an open K3 endpoint would let any container call `issue_vouchers(approved=True)`.
- Receipt facts come from any object with `payable_facts(case_id)` (K5). The running booking, gateway and staff services read them from intake's Postgres store. Without a store, `NoFacts` pays no receipts.
