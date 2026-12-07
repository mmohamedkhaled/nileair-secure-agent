#!/usr/bin/env bash
# Database roles and schemas (K8, C-38; M1 Table 7 stores, Table 13 roles). Owner: Rinal.
#
# Runs once, when the Postgres volume is first created (docker-entrypoint-initdb.d).
# - One LOGIN role per service, password from its Docker secret /run/secrets/db_<role>.
#   The parser sandbox, notifier and ops-feed simulator get no role (C-29).
# - One schema per data store, owned by nileair_admin (NOLOGIN). Owners add tables through
#   migrations run as nileair_admin; DEFAULT PRIVILEGES below then give each service exactly
#   the access M1 Table 13 lists, with no further grants needed.
# - The audit log (D6) is created here: insert-only for the gateway, read-only for staff
#   and alerts, and a trigger refuses UPDATE, DELETE and TRUNCATE for every role (C-33).
set -euo pipefail

secret() {  # print a secret's value; fail loudly (without the value) if it is missing
  local f="/run/secrets/$1"
  [[ -s "$f" ]] || { echo "missing secret $1" >&2; exit 1; }
  tr -d '\r\n' < "$f"
}

ROLES=(svc_webapp svc_harness svc_gateway svc_mcp svc_intake svc_retrieval svc_booking
       svc_staff svc_alerts ci_pipeline)

psql=(psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -q)

for role in "${ROLES[@]}"; do
  # Password passed as a psql variable and quoted by psql (:'pw'), never interpolated by bash.
  "${psql[@]}" -v role="$role" -v pw="$(secret "db_$role")" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L NOINHERIT', :'role', :'pw') \gexec
SQL
done

"${psql[@]}" <<'SQL'
-- Nobody but the owner may create objects in public; no role sees another's data by default.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON DATABASE nileair FROM PUBLIC;
CREATE EXTENSION IF NOT EXISTS vector;   -- pgvector, for D4 and D9

CREATE ROLE nileair_admin NOLOGIN;       -- owns every schema; migrations run as this role
GRANT CONNECT ON DATABASE nileair TO svc_webapp, svc_harness, svc_gateway, svc_mcp, svc_intake,
  svc_retrieval, svc_booking, svc_staff, svc_alerts, ci_pipeline;

CREATE SCHEMA d1_documents AUTHORIZATION nileair_admin;  -- raw uploads (2)
CREATE SCHEMA d2_facts     AUTHORIZATION nileair_admin;  -- validated case facts (2 -> 4)
CREATE SCHEMA d3_memory    AUTHORIZATION nileair_admin;  -- conversation memory (3)
CREATE SCHEMA d4_policy    AUTHORIZATION nileair_admin;  -- policy index, trusted (CI only)
CREATE SCHEMA d9_partner   AUTHORIZATION nileair_admin;  -- partner index, untrusted (2)
CREATE SCHEMA d41_bookings AUTHORIZATION nileair_admin;  -- bookings, seats, case state
CREATE SCHEMA d42_ledger   AUTHORIZATION nileair_admin;  -- voucher ledger
CREATE SCHEMA d5_queue     AUTHORIZATION nileair_admin;  -- approvals, handoffs, decisions
CREATE SCHEMA d6_audit     AUTHORIZATION nileair_admin;  -- audit log
CREATE SCHEMA webapp_state AUTHORIZATION nileair_admin;  -- sessions and limits (RQ-28)
CREATE SCHEMA alerts_state AUTHORIZATION nileair_admin;  -- alert state, exported audit heads

-- Schema access, M1 Table 13. RW = read and write; RO = read only.
CREATE FUNCTION pg_temp.grant_rw(s text, r text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', s, r);
  EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE nileair_admin IN SCHEMA %I '
                 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I', s, r);
  EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE nileair_admin IN SCHEMA %I '
                 'GRANT USAGE, SELECT ON SEQUENCES TO %I', s, r);
END $$;
CREATE FUNCTION pg_temp.grant_ro(s text, r text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', s, r);
  EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE nileair_admin IN SCHEMA %I '
                 'GRANT SELECT ON TABLES TO %I', s, r);
END $$;

SELECT pg_temp.grant_rw('d1_documents', 'svc_intake');
SELECT pg_temp.grant_rw('d2_facts',     'svc_intake');
SELECT pg_temp.grant_rw('d9_partner',   'svc_intake');
SELECT pg_temp.grant_ro('d2_facts',     'svc_gateway');
SELECT pg_temp.grant_rw('d3_memory',    'svc_harness');   -- own case only: RLS by the owner
SELECT pg_temp.grant_ro('d3_memory',    'svc_staff');
SELECT pg_temp.grant_rw('d4_policy',    'ci_pipeline');   -- only CI writes the policy index
SELECT pg_temp.grant_ro('d4_policy',    'svc_retrieval');
SELECT pg_temp.grant_ro('d9_partner',   'svc_retrieval');
SELECT pg_temp.grant_rw('d41_bookings', 'svc_mcp');
SELECT pg_temp.grant_rw('d41_bookings', 'svc_booking');
SELECT pg_temp.grant_rw('d42_ledger',   'svc_booking');
-- D5: the gateway files requests and handoffs, the dashboard writes decisions. The table
-- that holds decisions must REVOKE INSERT, UPDATE, DELETE FROM svc_gateway in its migration
-- (C-8, C-35); see infra/README.md.
SELECT pg_temp.grant_rw('d5_queue',     'svc_gateway');
SELECT pg_temp.grant_rw('d5_queue',     'svc_staff');
SELECT pg_temp.grant_rw('webapp_state', 'svc_webapp');
SELECT pg_temp.grant_rw('alerts_state', 'svc_alerts');

-- D6 audit log (K6 AuditEvent; C-24, C-33). Created here so its guarantees do not depend
-- on any service's code.
SET ROLE nileair_admin;
CREATE TABLE d6_audit.events (
  seq        bigint      PRIMARY KEY CHECK (seq >= 0),
  audit_id   text        NOT NULL UNIQUE,
  at         timestamptz NOT NULL,
  actor      text        NOT NULL CHECK (actor IN ('agent','passenger','staff','supervisor','system')),
  session_id text,
  case_id    text,
  tool       text,
  args       jsonb,
  status     text,
  detail     text        CHECK (length(detail) <= 500),
  prev_hash  char(64)    NOT NULL CHECK (prev_hash ~ '^[0-9a-f]{64}$'),
  hash       char(64)    NOT NULL UNIQUE CHECK (hash ~ '^[0-9a-f]{64}$')
);
CREATE FUNCTION d6_audit.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'the audit log is append-only (C-33)';
END $$;
CREATE TRIGGER events_no_update_or_delete BEFORE UPDATE OR DELETE ON d6_audit.events
  FOR EACH ROW EXECUTE FUNCTION d6_audit.refuse_change();
CREATE TRIGGER events_no_truncate BEFORE TRUNCATE ON d6_audit.events
  FOR EACH STATEMENT EXECUTE FUNCTION d6_audit.refuse_change();

-- Exported chain heads (audit-trail-design: "a place the gateway cannot write").
CREATE TABLE alerts_state.audit_heads (
  exported_at timestamptz NOT NULL DEFAULT now(),
  seq         bigint      NOT NULL,
  head        char(64)    NOT NULL CHECK (head ~ '^[0-9a-f]{64}$')
);
RESET ROLE;

GRANT USAGE ON SCHEMA d6_audit TO svc_gateway, svc_staff, svc_alerts;
GRANT INSERT, SELECT ON d6_audit.events TO svc_gateway;   -- no UPDATE, no DELETE
GRANT SELECT ON d6_audit.events TO svc_staff, svc_alerts;
GRANT INSERT, SELECT ON alerts_state.audit_heads TO svc_alerts;
SQL

echo "nileair: created ${#ROLES[@]} service roles, 11 schemas and the append-only audit log"
