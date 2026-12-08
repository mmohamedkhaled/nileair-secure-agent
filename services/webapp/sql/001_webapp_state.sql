-- Web-app limits that must outlive a restart (C-13, C-14, C-37; RQ-28). Owner: Khaled.
-- Only svc_webapp reads and writes webapp_state (Rinal's default privileges). Sessions and
-- login codes are not here on purpose: a session holds the K1 token, a credential that
-- stays out of any database (C-30, C-38), and codes are digests under a per-process key.
SET ROLE nileair_admin;

CREATE TABLE webapp_state.limit_events (          -- one row per counted event
  scope text             NOT NULL,                -- which limit, e.g. 'emails_per_pnr'
  key   text             NOT NULL,                -- what it counts per: a PNR, an IP, a session
  at    double precision NOT NULL                 -- epoch seconds, as the web app's clock
);
CREATE INDEX limit_events_scope_key ON webapp_state.limit_events (scope, key, at);

CREATE TABLE webapp_state.backoff (               -- growing wait after failed logins (C-37)
  key      text             PRIMARY KEY,          -- device on an address (DD-95)
  failures integer          NOT NULL,
  until    double precision NOT NULL
);

RESET ROLE;
