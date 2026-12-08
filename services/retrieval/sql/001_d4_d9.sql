-- D4 policy index and D9 partner index, with pgvector (C-7, C-19, C-26). Owner: Ganna.
-- Two stores, never one: trusted policy and untrusted partner text are written by different
-- identities (Rinal's default privileges: ci_pipeline writes D4, svc_intake writes D9,
-- svc_retrieval only reads both; M1 Table 13). Each table also refuses the other's kind of
-- chunk, so a partner text can never be stored as policy (T-5), whoever writes it.
-- The embedding column has no fixed size: the index holds one model's vectors at a time,
-- and the service that searches uses the same model (C-20).
SET ROLE nileair_admin;

CREATE TABLE d4_policy.chunks (
  owner       text    NOT NULL CHECK (owner = 'policy'),
  position    integer NOT NULL,
  chunk_id    text    NOT NULL,
  source      text    NOT NULL CHECK (source = 'policy'),
  doc_id      text    NOT NULL,
  doc_version text    NOT NULL,
  sha256      char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  text        text    NOT NULL CHECK (length(text) <= 4000),
  embedding   vector  NOT NULL,
  PRIMARY KEY (owner, chunk_id)
);

CREATE TABLE d9_partner.chunks (
  owner       text    NOT NULL CHECK (owner ~ '^[A-Z0-9-]{1,40}$'),   -- the partner ID
  position    integer NOT NULL,
  chunk_id    text    NOT NULL,
  source      text    NOT NULL CHECK (source = 'partner'),
  doc_id      text    NOT NULL,
  doc_version text    NOT NULL,
  sha256      char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  text        text    NOT NULL CHECK (length(text) <= 4000),
  embedding   vector  NOT NULL,
  PRIMARY KEY (owner, chunk_id)
);

RESET ROLE;
