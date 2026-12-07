-- D4.1 bookings, seats and case state; D4.2 voucher ledger. Owner: Mansour.
-- Run as the migration role after infra/postgres/init (schemas and default grants exist):
--   docker exec -i -u postgres nileair-postgres-1 psql -d nileair < services/booking/sql/001_d41_d42.sql
-- Status: written against booking.service's in-memory model; not yet run against Postgres
-- (the service still keeps these stores in memory, see services/booking/README.md).
BEGIN;
SET ROLE nileair_admin;   -- default privileges then give svc_booking read and write (K8)

CREATE TABLE d41_bookings.bookings (
  pnr            char(6)     PRIMARY KEY CHECK (pnr ~ '^[A-Z0-9]{6}$'),
  passenger_name text        NOT NULL CHECK (length(passenger_name) BETWEEN 1 AND 100),
  email          text        NOT NULL CHECK (email ~* '\.(invalid|example|test)$|@example\.(com|org|net)$'),
  ticketed_at    timestamptz NOT NULL,
  refunded       boolean     NOT NULL DEFAULT false
);

CREATE TABLE d41_bookings.flights (
  flight_id     text        PRIMARY KEY CHECK (flight_id ~ '^[A-Z0-9-]{3,16}$'),
  flight_number text        NOT NULL,
  origin        char(3)     NOT NULL CHECK (origin ~ '^[A-Z]{3}$'),
  destination   char(3)     NOT NULL CHECK (destination ~ '^[A-Z]{3}$'),
  departs_at    timestamptz NOT NULL,
  cabin         text        NOT NULL,
  status        text        NOT NULL CHECK (status IN ('scheduled','delayed','cancelled')),
  seats         integer     NOT NULL DEFAULT 0 CHECK (seats >= 0)
);

CREATE TABLE d41_bookings.segments (
  pnr       char(6) NOT NULL REFERENCES d41_bookings.bookings,
  position  integer NOT NULL,
  flight_id text    NOT NULL REFERENCES d41_bookings.flights,
  PRIMARY KEY (pnr, position)
);

CREATE TABLE d41_bookings.disruptions (       -- written only from signed ops events (C-21)
  flight_id    text        PRIMARY KEY REFERENCES d41_bookings.flights,
  status       text        NOT NULL CHECK (status IN ('delayed','cancelled')),
  announced_at timestamptz NOT NULL,
  event_id     text        NOT NULL UNIQUE    -- replay check survives restarts
);

CREATE TABLE d41_bookings.check_ins (
  pnr       char(6) NOT NULL REFERENCES d41_bookings.bookings,
  flight_id text    NOT NULL REFERENCES d41_bookings.flights,
  PRIMARY KEY (pnr, flight_id)
);

CREATE TABLE d41_bookings.cases (
  case_id             text        PRIMARY KEY CHECK (case_id ~ '^[A-Za-z0-9-]{3,40}$'),
  pnr                 char(6)     NOT NULL UNIQUE REFERENCES d41_bookings.bookings,  -- one case per booking (RG-10)
  disrupted_flight_id text        NOT NULL REFERENCES d41_bookings.flights,
  state               text        NOT NULL CHECK (state IN ('open','rebook_pending_confirmation',
                        'rebooked','compensated','awaiting_approval','handed_off','closed')),
  state_before_pending text,
  rebook_count        integer     NOT NULL DEFAULT 0 CHECK (rebook_count BETWEEN 0 AND 1),  -- C-17
  total_issued_cents  integer     NOT NULL DEFAULT 0 CHECK (total_issued_cents >= 0),
  email_sent          boolean     NOT NULL DEFAULT false,                   -- one per case (C-10)
  opened_at           timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE d41_bookings.rebook_confirmations (   -- the passenger's click (C-17, RQ-26)
  case_id      text        PRIMARY KEY REFERENCES d41_bookings.cases,
  flight_id    text        NOT NULL REFERENCES d41_bookings.flights,
  session_id   text        NOT NULL,
  confirmed_at timestamptz NOT NULL,
  consumed     boolean     NOT NULL DEFAULT false
);

CREATE TABLE d42_ledger.vouchers (                  -- insert-only in practice; see trigger
  voucher_id   text        PRIMARY KEY CHECK (voucher_id ~ '^V-[A-Z]{10}$'),
  case_id      text        NOT NULL,
  kind         text        NOT NULL CHECK (kind IN ('partner_hotel','partner_meal','travel_credit')),
  expense_type text        NOT NULL CHECK (expense_type IN ('hotel','meal','transport','other_receipted')),
  partner_id   text,
  amount_cents integer     NOT NULL CHECK (amount_cents BETWEEN 0 AND 14000),   -- no line above $140
  service_day  date        NOT NULL,
  fact_id      text        UNIQUE,              -- a receipt is repaid at most once
  issued_at    timestamptz NOT NULL DEFAULT now(),
  issued_by    text        NOT NULL CHECK (issued_by = 'agent' OR issued_by ~ '^[A-Z]{2,5}-[0-9]{2,4}$')
);
CREATE INDEX vouchers_case ON d42_ledger.vouchers (case_id);
CREATE INDEX vouchers_day ON d42_ledger.vouchers (issued_at);

CREATE FUNCTION d42_ledger.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'the voucher ledger is append-only; void a voucher with a new record';
END $$;
CREATE TRIGGER vouchers_append_only BEFORE UPDATE OR DELETE ON d42_ledger.vouchers
  FOR EACH ROW EXECUTE FUNCTION d42_ledger.refuse_change();

-- R-07: the day's automated (agent-issued) voucher total for the spend alerts (BO-5, C-25).
-- svc_alerts reads this view only, never the ledger rows.
CREATE VIEW d42_ledger.daily_agent_totals AS
  SELECT (issued_at AT TIME ZONE 'UTC')::date AS day, sum(amount_cents)::bigint AS cents
  FROM d42_ledger.vouchers WHERE issued_by = 'agent' GROUP BY 1;

RESET ROLE;
GRANT USAGE ON SCHEMA d42_ledger TO svc_alerts;
GRANT SELECT ON d42_ledger.daily_agent_totals TO svc_alerts;
COMMIT;
