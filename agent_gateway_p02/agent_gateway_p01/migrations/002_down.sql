BEGIN;
DROP INDEX IF EXISTS idx_outbox_claim;
DROP INDEX IF EXISTS idx_execution_retry;
ALTER TABLE outbox_events DROP COLUMN IF EXISTS claim_token, DROP COLUMN IF EXISTS claimed_until;
ALTER TABLE tool_executions DROP COLUMN IF EXISTS last_error, DROP COLUMN IF EXISTS next_attempt_at, DROP COLUMN IF EXISTS attempt_count, DROP COLUMN IF EXISTS reserved_cost;
COMMIT;
