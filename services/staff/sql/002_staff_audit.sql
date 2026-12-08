-- Staff actions go into the same append-only audit chain as the gateway's (C-24, C-18;
-- audit-trail design). Owner: Mansour, with Rinal (R-M4d). 8 Dec 2026.
-- Rinal's init lets svc_staff only read d6_audit.events; staff need to append their own
-- rows (approvals, kill switch, every read of a case). No UPDATE or DELETE: her trigger
-- refuses both for every role anyway (C-33).
GRANT INSERT ON d6_audit.events TO svc_staff;
