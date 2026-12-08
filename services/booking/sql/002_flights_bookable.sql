-- Two additions for the Postgres version of BookingService. Owner: Mansour; 8 Dec 2026.
-- * flights.bookable: which flights the service may rebook onto (its alternatives, with
--   seats), as opposed to flights that are only on a booking (in memory: ``flights``).
-- * vouchers.seq: the order vouchers were issued in. Lines issued together share one
--   timestamp, and the ledger is read back in issue order, as in memory.
SET ROLE nileair_admin;
ALTER TABLE d41_bookings.flights ADD COLUMN bookable boolean NOT NULL DEFAULT false;
ALTER TABLE d42_ledger.vouchers ADD COLUMN seq bigserial;
RESET ROLE;
