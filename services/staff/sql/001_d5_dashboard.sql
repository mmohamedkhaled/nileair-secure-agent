-- D5 tables the staff dashboard writes: decisions, kill switch, case assignments, held
-- flight-ops events. Owner: Mansour (with Khalil, who owns the gateway's D5 tables:
-- approval items, handoffs, revoked tokens).
-- Status: written against the in-memory D5 (services/gateway/d5.py) and the dashboard;
-- not yet run against Postgres.
BEGIN;
SET ROLE nileair_admin;

CREATE TABLE d5_queue.decisions (                -- K6 ApprovalDecision (C-35, C-18)
  item_id    text        PRIMARY KEY,           -- one decision per item
  decision   text        NOT NULL CHECK (decision IN ('approved','rejected')),
  decided_by text        NOT NULL CHECK (decided_by ~ '^SUP-[0-9]{2,4}$'),   -- supervisors only
  decided_at timestamptz NOT NULL DEFAULT now(),
  comment    text        CHECK (length(comment) <= 300)
);

CREATE TABLE d5_queue.kill_switch (              -- K6 KillSwitch history; newest row wins (C-22)
  id         bigserial   PRIMARY KEY,
  engaged    boolean     NOT NULL,
  changed_by text        NOT NULL CHECK (changed_by ~ '^SUP-[0-9]{2,4}$'),
  changed_at timestamptz NOT NULL DEFAULT now(),
  reason     text        NOT NULL CHECK (length(reason) BETWEEN 10 AND 300)
);

CREATE TABLE d5_queue.assignments (              -- C-36: CS staff see only these cases
  case_id     text        PRIMARY KEY,
  staff_id    text        NOT NULL CHECK (staff_id ~ '^[A-Z]{2,5}-[0-9]{2,4}$'),
  assigned_by text        NOT NULL CHECK (assigned_by ~ '^SUP-[0-9]{2,4}$'),
  assigned_at timestamptz NOT NULL DEFAULT now()
);

RESET ROLE;
-- R-03 (C-8, C-35, T-34): the schema-wide default grant gave svc_gateway write access to
-- every D5 table. It may read decisions and the kill switch, never write them.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON d5_queue.decisions   FROM svc_gateway;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON d5_queue.kill_switch FROM svc_gateway;
REVOKE ALL ON d5_queue.assignments FROM svc_gateway;
-- Decisions and kill-switch changes are history: nobody edits or deletes them.
REVOKE UPDATE, DELETE, TRUNCATE ON d5_queue.decisions, d5_queue.kill_switch FROM svc_staff;
COMMIT;
