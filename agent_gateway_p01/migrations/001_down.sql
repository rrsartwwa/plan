-- DESTRUCTIVE: development/staging only. Production requires backup and explicit approval.
BEGIN;
DROP TABLE IF EXISTS security_audit;
DROP TABLE IF EXISTS outbox_events;
DROP TABLE IF EXISTS budget_reservations;
DROP TABLE IF EXISTS execution_attempts;
DROP TABLE IF EXISTS tool_executions;
DROP TABLE IF EXISTS tasks;
DROP TABLE IF EXISTS agents;
DROP TABLE IF EXISTS tenants;
DROP FUNCTION IF EXISTS app.current_tenant_id();
-- Do not drop shared schema app or pgcrypto extension.
COMMIT;
