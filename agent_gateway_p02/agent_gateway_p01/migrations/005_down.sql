BEGIN;
DROP INDEX IF EXISTS idx_execution_lease_recovery;
ALTER TABLE budget_reservations DROP COLUMN IF EXISTS fencing_token;
ALTER TABLE tool_executions
    DROP COLUMN IF EXISTS fencing_token,
    DROP COLUMN IF EXISTS lease_until,
    DROP COLUMN IF EXISTS lease_owner;
DROP INDEX IF EXISTS idx_outbox_ready;
ALTER TABLE outbox_events DROP CONSTRAINT IF EXISTS outbox_events_status_check;
ALTER TABLE outbox_events
    DROP COLUMN IF EXISTS last_error,
    DROP COLUMN IF EXISTS redis_message_id,
    DROP COLUMN IF EXISTS next_attempt_at,
    DROP COLUMN IF EXISTS fencing_token,
    DROP COLUMN IF EXISTS lease_until,
    DROP COLUMN IF EXISTS lease_owner,
    DROP COLUMN IF EXISTS attempts,
    DROP COLUMN IF EXISTS status;
COMMIT;
