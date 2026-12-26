CREATE ROLE worker_runtime LOGIN PASSWORD 'worker_dev_only_password';
GRANT CONNECT ON DATABASE gateway TO worker_runtime;
GRANT USAGE ON SCHEMA public, app TO worker_runtime;
GRANT SELECT ON tenants, tasks, tool_executions, tenant_tool_policies, budget_reservations TO worker_runtime;
GRANT UPDATE (used_tool_calls, budget_reserved, budget_spent, updated_at) ON tasks TO worker_runtime;
GRANT UPDATE (status, attempt_count, reserved_cost, last_error, next_attempt_at, completed_at, result,
			  lease_owner, lease_until, fencing_token) ON tool_executions TO worker_runtime;
GRANT INSERT, UPDATE (status, fencing_token) ON budget_reservations TO worker_runtime;
GRANT INSERT ON outbox_events TO worker_runtime;
GRANT INSERT ON security_audit TO worker_runtime;
-- Worker cannot admit tasks, change policies, DELETE, own tables, or BYPASSRLS.
