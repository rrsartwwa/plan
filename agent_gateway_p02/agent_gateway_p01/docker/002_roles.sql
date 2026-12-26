CREATE ROLE gateway_runtime LOGIN PASSWORD 'dev_only_password';
GRANT CONNECT ON DATABASE gateway TO gateway_runtime;
GRANT USAGE ON SCHEMA public, app TO gateway_runtime;
GRANT SELECT ON tenants, agents, tasks, tool_executions, tenant_tool_policies, security_audit TO gateway_runtime;
GRANT INSERT ON tasks, tool_executions, outbox_events, security_audit TO gateway_runtime;
GRANT UPDATE (status, cancel_requested_at, updated_at) ON tasks TO gateway_runtime;
-- Gateway cannot settle budgets, publish the Outbox, DELETE rows, or BYPASSRLS.
