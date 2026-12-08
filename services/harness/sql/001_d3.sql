-- D3 conversation memory (C-15; M1 Table 13; R-02). Owner: Khaled. 8 Dec 2026.
-- svc_harness reads and writes only the conversation it is working on: each transaction
-- declares it with set_config('nileair.case_id', <key>, true), and row-level security shows
-- and accepts only that key's rows, so a query without a filter still cannot reach another
-- passenger's chat. This guards against a missing WHERE, not against a compromised process:
-- svc_harness sets the key itself, and it runs inside the web app, which already holds every
-- session's case. svc_staff reads every transcript (process 5); which cases a staff member
-- may open is the dashboard's rule (C-36).
SET ROLE nileair_admin;

CREATE TABLE d3_memory.turns (
  seq                bigserial   PRIMARY KEY,
  key                text        NOT NULL CHECK (length(key) BETWEEN 1 AND 200),
  passenger_text     text        NOT NULL,   -- the original, for staff and handoffs
  passenger_redacted text        NOT NULL,   -- the only version the model sees (C-15)
  agent_text         text        NOT NULL,
  created_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX turns_key ON d3_memory.turns (key, seq);

ALTER TABLE d3_memory.turns ENABLE ROW LEVEL SECURITY;
CREATE POLICY harness_own_conversation ON d3_memory.turns TO svc_harness
  USING (key = current_setting('nileair.case_id', true))
  WITH CHECK (key = current_setting('nileair.case_id', true));
CREATE POLICY staff_read_transcripts ON d3_memory.turns FOR SELECT TO svc_staff
  USING (true);

RESET ROLE;
