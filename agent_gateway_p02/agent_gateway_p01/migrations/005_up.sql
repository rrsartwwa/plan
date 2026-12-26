BEGIN;

ALTER TABLE outbox_events
    ADD COLUMN status text NOT NULL DEFAULT 'pending',
    ADD COLUMN attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    ADD COLUMN lease_owner text,
    ADD COLUMN lease_until timestamptz,
    ADD COLUMN fencing_token bigint NOT NULL DEFAULT 0 CHECK (fencing_token >= 0),
    ADD COLUMN next_attempt_at timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN redis_message_id text,
    ADD COLUMN last_error text;

UPDATE outbox_events SET status='published' WHERE published_at IS NOT NULL;
ALTER TABLE outbox_events ADD CONSTRAINT outbox_events_status_check
    CHECK (status IN ('pending','publishing','published','dead'));
CREATE INDEX idx_outbox_ready
    ON outbox_events(tenant_id,next_attempt_at,created_at,id)
    WHERE status IN ('pending','publishing');

ALTER TABLE tool_executions
    ADD COLUMN lease_owner text,
    ADD COLUMN lease_until timestamptz,
    ADD COLUMN fencing_token bigint NOT NULL DEFAULT 0 CHECK (fencing_token >= 0);
CREATE INDEX idx_execution_lease_recovery
    ON tool_executions(tenant_id,lease_until,id)
    WHERE status='RUNNING';

ALTER TABLE budget_reservations
    ADD COLUMN fencing_token bigint NOT NULL DEFAULT 0 CHECK (fencing_token >= 0);

COMMIT;
