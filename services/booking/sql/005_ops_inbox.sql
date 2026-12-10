-- The flight-ops inbox's state (C-21), moved from svc-booking's memory to Postgres: RG-45
-- and RG-46 from the stack canaries of 10 Dec 2026 (booking/ops_pg.py). Owner: Mansour.
-- svc_booking receives the events and writes all three tables. svc_staff confirms or
-- discards held events one by one: it reads ops_held and deletes the row it takes. No other
-- role may read or write them.
SET ROLE nileair_admin;

CREATE TABLE d41_bookings.ops_seen (            -- an accepted event, kept until it expires
  event_id   text        PRIMARY KEY CHECK (event_id ~ '^[A-Za-z0-9_-]{8,64}$'),
  expires_at timestamptz NOT NULL
);

CREATE TABLE d41_bookings.ops_cancellations (   -- arrival times, for the one-hour count
  event_id    text        PRIMARY KEY CHECK (event_id ~ '^[A-Za-z0-9_-]{8,64}$'),
  received_at timestamptz NOT NULL
);

CREATE TABLE d41_bookings.ops_held (            -- over the hour's threshold: a person decides
  event_id    text        PRIMARY KEY CHECK (event_id ~ '^[A-Za-z0-9_-]{8,64}$'),
  event       jsonb       NOT NULL CHECK (event ->> 'event_id' = event_id),
  received_at timestamptz NOT NULL
);

-- The schema's default privileges (infra/postgres/init) give svc_booking and svc_mcp read
-- and write on every new table in d41_bookings. Replace them with what each role needs.
REVOKE ALL ON d41_bookings.ops_seen, d41_bookings.ops_cancellations, d41_bookings.ops_held
  FROM svc_booking, svc_mcp;
GRANT SELECT, INSERT, DELETE
  ON d41_bookings.ops_seen, d41_bookings.ops_cancellations, d41_bookings.ops_held
  TO svc_booking;
GRANT SELECT, DELETE ON d41_bookings.ops_held TO svc_staff;
