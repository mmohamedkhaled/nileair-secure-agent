-- K3 in process, narrowed per container (final review of the Postgres branch, 8 Dec 2026).
-- Owner: Mansour, with Rinal. 003 gave the gateway, the web app and staff read and write on
-- every booking table, only because they share PostgresBookingService. Its writes now name
-- only the columns that changed, so each role gets the columns its own K3 calls change.
--
-- svc_webapp faces the internet. It opens a case (check_eligibility) and records the
-- passenger's click (record_rebook_confirmation, R-M6a); it reads everything else. It can
-- neither issue a voucher nor change a total, a booking, a flight or a seat.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA d41_bookings FROM svc_webapp;
REVOKE INSERT ON d42_ledger.vouchers FROM svc_webapp;
REVOKE USAGE, SELECT ON ALL SEQUENCES IN SCHEMA d42_ledger FROM svc_webapp;
GRANT INSERT ON d41_bookings.cases, d41_bookings.rebook_confirmations TO svc_webapp;
GRANT UPDATE (state, state_before_pending) ON d41_bookings.cases TO svc_webapp;
GRANT UPDATE (flight_id, session_id, confirmed_at)
  ON d41_bookings.rebook_confirmations TO svc_webapp;
--
-- svc_gateway runs the agent's K3 writes: open a case, rebook on a recorded click (a seat,
-- the segment's flight, the click consumed), pay (append vouchers, the case total), email
-- once, hand off and close. It never edits a booking, a disruption or a check-in, never
-- adds a flight, and deletes nothing.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA d41_bookings FROM svc_gateway;
GRANT INSERT ON d41_bookings.cases TO svc_gateway;
GRANT UPDATE (state, state_before_pending, rebook_count, total_issued_cents, email_sent)
  ON d41_bookings.cases TO svc_gateway;
GRANT UPDATE (seats) ON d41_bookings.flights TO svc_gateway;
GRANT UPDATE (flight_id) ON d41_bookings.segments TO svc_gateway;
GRANT UPDATE (consumed) ON d41_bookings.rebook_confirmations TO svc_gateway;
--
-- svc_staff keeps 003's grants: confirming held ops events one by one (apply_ops_status)
-- and manual vouchers touch flights, disruptions, bookings' segments and cases.
