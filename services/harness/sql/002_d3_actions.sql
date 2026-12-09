-- D3: each turn's action record (DD-117). Owner: Khaled. 9 Dec 2026.
-- What NileAir's systems did during the turn, built by the harness from the gateway's
-- answers (minimised and redacted, no free text). Later turns show it to the model so it
-- does not lose track of vouchers, emails and flight IDs. Existing rows get an empty record.
SET ROLE nileair_admin;

ALTER TABLE d3_memory.turns
  ADD COLUMN actions text NOT NULL DEFAULT '' CHECK (length(actions) <= 20000);

RESET ROLE;
