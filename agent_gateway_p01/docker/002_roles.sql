CREATE ROLE gateway_runtime LOGIN PASSWORD 'dev_only_password';
GRANT CONNECT ON DATABASE gateway TO gateway_runtime;
GRANT USAGE ON SCHEMA public, app TO gateway_runtime;
GRANT SELECT, INSERT, UPDATE ON agents, tasks, tool_executions, execution_attempts, budget_reservations, outbox_events, security_audit TO gateway_runtime;
GRANT SELECT ON tenants TO gateway_runtime;
-- No DELETE and no BYPASSRLS. Production credentials must be externally managed.
