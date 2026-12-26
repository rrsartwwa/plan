BEGIN;
ALTER TABLE tasks ADD COLUMN name text NOT NULL DEFAULT '';
ALTER TABLE tasks ADD COLUMN create_idempotency_key text;
CREATE UNIQUE INDEX idx_tasks_create_idempotency
    ON tasks(tenant_id, agent_id, create_idempotency_key)
    WHERE create_idempotency_key IS NOT NULL;

ALTER TABLE tool_executions ADD COLUMN request_payload jsonb NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE tool_executions ADD COLUMN result jsonb;
ALTER TABLE tool_executions ADD COLUMN estimated_cost numeric(20,6) NOT NULL DEFAULT 0.001
    CHECK (estimated_cost >= 0);
COMMIT;
