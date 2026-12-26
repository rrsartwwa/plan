CREATE ROLE publisher_runtime LOGIN PASSWORD 'publisher_dev_only_password';
GRANT CONNECT ON DATABASE gateway TO publisher_runtime;
GRANT USAGE ON SCHEMA public, app TO publisher_runtime;
GRANT SELECT ON tenants, outbox_events TO publisher_runtime;
GRANT UPDATE (status, attempts, lease_owner, lease_until, fencing_token,
              next_attempt_at, published_at, redis_message_id, last_error)
    ON outbox_events TO publisher_runtime;
-- Publisher cannot read executions, mutate tasks/policies, DELETE, or BYPASSRLS.
