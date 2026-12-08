-- D1 (uploads, raw files, previews) and D2 (case facts, K5). Owner: Ganna. 8 Dec 2026.
-- Rinal's default privileges give svc_intake read and write on d1_documents and d2_facts,
-- and svc_gateway read on d2_facts (TB-7a). The grants below add only what M1 Table 13 and
-- the agreed flows need, and narrow the rest:
-- * facts are versioned, never rewritten: no role may UPDATE or DELETE a fact version (K5);
-- * the booking service reads facts to pay receipts (RG-08, R-M4b);
-- * staff review reads the queue and the re-encoded previews, records decisions as new
--   fact versions, and can never read a raw upload (C-11: receipts as images only).
SET ROLE nileair_admin;

CREATE TABLE d1_documents.uploads (               -- UploadRecord: codes and hashes, no text
  seq                bigserial   UNIQUE,           -- insertion order
  upload_id          text        PRIMARY KEY,
  case_id            text        NOT NULL,
  sha256             char(64)    NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  kind               text        CHECK (kind IN ('pdf', 'png', 'jpeg', 'csv')),
  size               integer     NOT NULL CHECK (size >= 0),
  pages              integer     NOT NULL DEFAULT 0,
  received_at        timestamptz NOT NULL,
  status             text        NOT NULL,
  reason             text,
  dhash              text        CHECK (dhash ~ '^[0-9]{1,80}$'),  -- 256-bit, as decimal
  window_start       date        NOT NULL,
  window_end         date        NOT NULL,
  fact_id            text,
  sampled_for_review boolean     NOT NULL DEFAULT false
);
CREATE INDEX uploads_case ON d1_documents.uploads (case_id);
CREATE INDEX uploads_sha ON d1_documents.uploads (sha256);

CREATE TABLE d1_documents.raw_files (             -- the passenger's file as uploaded
  key       text        PRIMARY KEY,
  data      bytea       NOT NULL,
  stored_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE d1_documents.previews (              -- page 1, re-encoded by the sandbox (C-11)
  key       text        PRIMARY KEY CHECK (key LIKE '%/preview.png'),
  data      bytea       NOT NULL CHECK (substring(data from 1 for 8) = '\x89504e470d0a1a0a'::bytea),
  stored_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE d2_facts.fact_versions (             -- K5 CaseFact; the newest version counts
  seq                   bigserial   UNIQUE,
  fact_id               text        NOT NULL,
  version               integer     NOT NULL CHECK (version >= 1),
  case_id               text        NOT NULL,
  upload_sha256         char(64)    NOT NULL CHECK (upload_sha256 ~ '^[0-9a-f]{64}$'),
  expense_type          text        NOT NULL,
  amount_cents          integer     NOT NULL CHECK (amount_cents BETWEEN 0 AND 1000000),
  currency              char(3)     NOT NULL CHECK (currency = 'USD'),
  expense_date          date        NOT NULL,
  flags                 text[]      NOT NULL DEFAULT '{}',
  original_amount_cents integer     CHECK (original_amount_cents BETWEEN 0 AND 100000000),
  original_currency     char(3),
  decided_by            text        CHECK (length(decided_by) <= 64),
  decided_at            timestamptz,
  recorded_at           timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (fact_id, version)
);
CREATE INDEX fact_versions_case ON d2_facts.fact_versions (case_id);

-- The newest version of each fact: what every reader uses.
CREATE VIEW d2_facts.latest_facts AS
  SELECT DISTINCT ON (fact_id) * FROM d2_facts.fact_versions ORDER BY fact_id, version DESC;

RESET ROLE;
-- Facts are immutable: decisions add versions (K5).
REVOKE UPDATE, DELETE, TRUNCATE ON d2_facts.fact_versions FROM svc_intake;
-- The booking service pays receipts from facts it reads itself (RG-08, R-M4b).
GRANT USAGE ON SCHEMA d2_facts TO svc_booking, svc_staff;
GRANT SELECT ON d2_facts.fact_versions, d2_facts.latest_facts TO svc_booking;
-- Staff review (RG-12): the queue, the previews and new fact versions; never raw files.
GRANT SELECT, INSERT ON d2_facts.fact_versions TO svc_staff;
GRANT SELECT ON d2_facts.latest_facts TO svc_staff;
GRANT USAGE, SELECT ON SEQUENCE d2_facts.fact_versions_seq_seq TO svc_staff;
GRANT USAGE ON SCHEMA d1_documents TO svc_staff;
GRANT SELECT ON d1_documents.uploads, d1_documents.previews TO svc_staff;
GRANT UPDATE (status, fact_id) ON d1_documents.uploads TO svc_staff;
