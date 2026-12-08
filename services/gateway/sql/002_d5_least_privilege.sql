-- D5 least privilege (final review of the Postgres branch, 8 Dec 2026). Owner: Khalil.
-- 001 left Rinal's default UPDATE on every column of the gateway's tables. The agent's side
-- only files requests, marks one consumed, opens handoffs and revokes tokens, so it may set
-- consumed_at and nothing else: it cannot move an approval to another case or kind,
-- un-revoke a token by rewriting it, or close a handoff. Staff decide through
-- d5_queue.decisions and never write handoffs.
REVOKE UPDATE ON d5_queue.approval_items FROM svc_gateway;
GRANT UPDATE (consumed_at) ON d5_queue.approval_items TO svc_gateway;  -- also FOR UPDATE
REVOKE UPDATE, DELETE, TRUNCATE ON d5_queue.handoffs, d5_queue.revoked_tokens FROM svc_gateway;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON d5_queue.handoffs FROM svc_staff;
