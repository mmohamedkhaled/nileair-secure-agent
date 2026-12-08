-- K3 runs in process in the gateway, the web app and the staff dashboard (Mansour's design,
-- documented in booking/main.py). With its state in Postgres, each of those containers
-- reaches these tables with its OWN role, so every database password stays in its own
-- container (C-38, Rinal's test). They get what K3 does, and no more: bookings, flights,
-- cases and confirmations read and written; the voucher ledger read and appended (his
-- trigger refuses UPDATE and DELETE for everyone). Owner: Mansour, with Rinal. 8 Dec 2026.
GRANT USAGE ON SCHEMA d41_bookings, d42_ledger TO svc_gateway, svc_webapp, svc_staff;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA d41_bookings
  TO svc_gateway, svc_webapp, svc_staff;
GRANT SELECT, INSERT ON d42_ledger.vouchers TO svc_gateway, svc_webapp, svc_staff;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA d42_ledger TO svc_gateway, svc_webapp, svc_staff;
-- R-M4(c): the MCP server rebooks through K3 inside the gateway, so svc_mcp writes nothing.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA d41_bookings FROM svc_mcp;
