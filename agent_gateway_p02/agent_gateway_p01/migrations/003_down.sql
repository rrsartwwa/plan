BEGIN;
DROP TABLE IF EXISTS tenant_tool_policies;
ALTER TABLE tool_executions DROP COLUMN IF EXISTS signed_task_context;
COMMIT;