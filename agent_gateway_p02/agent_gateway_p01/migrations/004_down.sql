BEGIN;
ALTER TABLE tool_executions DROP COLUMN IF EXISTS estimated_cost;
ALTER TABLE tool_executions DROP COLUMN IF EXISTS result;
ALTER TABLE tool_executions DROP COLUMN IF EXISTS request_payload;
DROP INDEX IF EXISTS idx_tasks_create_idempotency;
ALTER TABLE tasks DROP COLUMN IF EXISTS create_idempotency_key;
ALTER TABLE tasks DROP COLUMN IF EXISTS name;
COMMIT;
