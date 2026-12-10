-- D1: the receipt key (RQ-33, 10 Dec 2026). Owner: Ganna.
-- SHA-256 of every digit a receipt shows, in order (intake.tamper.receipt_key): a re-saved,
-- re-photographed or re-typed copy keeps it, so a copy is caught where the image hash is too
-- far. A hash only: D1 still holds no document text. NULL when a receipt has too few digits.
SET ROLE nileair_admin;

ALTER TABLE d1_documents.uploads
  ADD COLUMN receipt_key char(64) CHECK (receipt_key ~ '^[0-9a-f]{64}$');
CREATE INDEX uploads_receipt_key ON d1_documents.uploads (receipt_key);

RESET ROLE;
