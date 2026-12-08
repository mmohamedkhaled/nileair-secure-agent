-- D5, the gateway's half (K6; C-8, C-31, C-35). Owner: Khalil. Postgres version 8 Dec 2026.
-- Applied by the db-migrate job (dbkit) before services/staff/sql (decisions, kill switch).
-- Rinal's default privileges give svc_gateway and svc_staff read and write on d5_queue;
-- the REVOKEs below narrow that: the agent's side files and consumes requests, opens
-- handoffs and revokes tokens; staff only read what the agent filed (they decide through
-- d5_queue.decisions, which only staff may write: services/staff/sql, R-03).
SET ROLE nileair_admin;

CREATE TABLE d5_queue.approval_items (           -- K6 ApprovalItem: no status, no approver (C-35)
  item_id     text        PRIMARY KEY,
  case_id     text        NOT NULL,
  kind        text        NOT NULL CHECK (kind IN ('over_cap', 'exception')),
  reason      text        NOT NULL CHECK (length(reason) BETWEEN 1 AND 300),
  filed_at    timestamptz NOT NULL,
  consumed_at timestamptz                         -- set once, when the approval is used
);
CREATE INDEX approval_items_case ON d5_queue.approval_items (case_id);

CREATE TABLE d5_queue.handoffs (                 -- one open handoff per case (C-31)
  case_id   text        PRIMARY KEY,
  opened_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE d5_queue.revoked_tokens (           -- token IDs refused after handoff or kill
  jti        text        PRIMARY KEY,
  revoked_at timestamptz NOT NULL DEFAULT now()
);

RESET ROLE;
REVOKE DELETE, TRUNCATE ON d5_queue.approval_items, d5_queue.revoked_tokens FROM svc_gateway;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON d5_queue.approval_items FROM svc_staff;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON d5_queue.revoked_tokens FROM svc_staff;
