BEGIN;
ALTER TABLE tool_executions ADD COLUMN signed_task_context text;

CREATE TABLE tenant_tool_policies (
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    tool_name text NOT NULL,
    policy_version text NOT NULL,
    enabled boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, tool_name)
);

ALTER TABLE tenant_tool_policies ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_tool_policies FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON tenant_tool_policies
    USING (tenant_id = app.current_tenant_id())
    WITH CHECK (tenant_id = app.current_tenant_id());

CREATE INDEX idx_tenant_tool_policies_version
    ON tenant_tool_policies(tenant_id, policy_version, enabled);
COMMIT;