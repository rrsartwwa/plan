from datetime import datetime, timedelta, timezone
import os

import jwt
import pytest
from fastapi.testclient import TestClient

from agent_gateway.main import create_app


@pytest.fixture(autouse=True)
def gateway_env(monkeypatch):
    monkeypatch.delenv("GATEWAY_DATABASE_URL", raising=False)
    monkeypatch.setenv("JWT_SECRET", "test-secret-for-p0-must-be-at-least-32-bytes")
    monkeypatch.setenv("JWT_ISSUER", "gateway-test")
    monkeypatch.setenv("JWT_AUDIENCE", "agent-gateway")
    monkeypatch.setenv("AGENT_MAX_TOOL_CALLS", "2")
    monkeypatch.setenv("AGENT_MAX_BUDGET_USD", "2")


def token(
    *,
    tenant="tenant-a",
    agent="agent-123",
    permissions=None,
    roles=None,
    expired=False,
):
    now = datetime.now(timezone.utc)
    claims = {
        "sub": "user-123",
        "tenant_id": tenant,
        "agent_id": agent,
        "permissions": permissions or ["tool:repository.read"],
        "roles": roles or [],
        "iss": "gateway-test",
        "aud": "agent-gateway",
        "iat": now,
        "exp": now - timedelta(minutes=1) if expired else now + timedelta(minutes=10),
    }
    return jwt.encode(claims, "test-secret-for-p0-must-be-at-least-32-bytes", algorithm="HS256")


@pytest.fixture
def client():
    return TestClient(create_app())


def auth(token_value):
    return {"Authorization": f"Bearer {token_value}"}


def create_task(client, token_value, agent="agent-123"):
    return client.post(
        "/tasks",
        headers=auth(token_value),
        json={"agent_id": agent, "name": "P0 test task"},
    )


def test_sec_001_invalid_token_is_denied(client):
    response = client.post(
        "/tasks",
        headers=auth("not-a-valid-token"),
        json={"agent_id": "agent-123", "name": "task"},
    )
    assert response.status_code == 401


def test_sec_001_expired_token_is_denied(client):
    response = create_task(client, token(expired=True))
    assert response.status_code == 401


def test_sec_002_disallowed_tool_is_denied(client):
    valid = token()
    task = create_task(client, valid)
    response = client.post(
        f"/tasks/{task.json()['task_id']}/tools/execute",
        headers=auth(valid),
        json={"tool": "kubernetes.delete", "action": "delete"},
    )
    assert response.status_code == 403
    assert response.json()["detail"]["decision"] == "DENY"


def test_sec_002_missing_permission_is_denied(client):
    valid = token(permissions=["tool:repository.create_pr"])
    task = create_task(client, valid)
    response = client.post(
        f"/tasks/{task.json()['task_id']}/tools/execute",
        headers=auth(valid),
        json={"tool": "repository.read", "action": "read"},
    )
    assert response.status_code == 403


def test_sec_003_cross_tenant_task_is_not_visible(client):
    tenant_a = token(tenant="tenant-a")
    tenant_b = token(tenant="tenant-b")
    task = create_task(client, tenant_a)
    response = client.get(
        f"/tasks/{task.json()['task_id']}",
        headers=auth(tenant_b),
    )
    assert response.status_code == 404


def test_cross_tenant_cancel_is_not_visible(client):
    tenant_a = token(tenant="tenant-a")
    tenant_b = token(tenant="tenant-b")
    task = create_task(client, tenant_a)
    response = client.post(
        f"/tasks/{task.json()['task_id']}/cancel",
        headers=auth(tenant_b),
    )
    assert response.status_code == 404


def test_kill_switch_blocks_new_tool_execution(client):
    valid = token()
    task = create_task(client, valid)
    task_id = task.json()["task_id"]
    assert client.post(
        f"/tasks/{task_id}/cancel",
        headers=auth(valid),
    ).status_code == 200
    response = client.post(
        f"/tasks/{task_id}/tools/execute",
        headers=auth(valid),
        json={"tool": "repository.read", "action": "read"},
    )
    assert response.status_code == 409


def test_tool_limit_is_enforced(client):
    valid = token()
    task = create_task(client, valid)
    task_id = task.json()["task_id"]
    for _ in range(2):
        response = client.post(
            f"/tasks/{task_id}/tools/execute",
            headers=auth(valid),
            json={"tool": "repository.read", "action": "read"},
        )
        assert response.status_code == 200
    response = client.post(
        f"/tasks/{task_id}/tools/execute",
        headers=auth(valid),
        json={"tool": "repository.read", "action": "read"},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == "tool-limit-exceeded"


def test_agent_cannot_change_identity(client):
    valid = token(agent="agent-123")
    response = create_task(client, valid, agent="agent-456")
    assert response.status_code == 403


def test_admin_cancel_requires_admin_role(client):
    valid = token()
    task = create_task(client, valid)
    response = client.post(
        f"/admin/tasks/{task.json()['task_id']}/cancel",
        headers=auth(valid),
    )
    assert response.status_code == 403


def test_budget_is_enforced(client):
    valid = token()
    task = create_task(client, valid)
    task_id = task.json()["task_id"]
    first = client.post(
        f"/tasks/{task_id}/tools/execute",
        headers=auth(valid),
        json={"tool": "repository.read", "action": "read", "cost_usd": 1.5},
    )
    assert first.status_code == 200
    second = client.post(
        f"/tasks/{task_id}/tools/execute",
        headers=auth(valid),
        json={"tool": "repository.read", "action": "read", "cost_usd": 1.0},
    )
    assert second.status_code == 409
    assert second.json()["detail"]["reason"] == "budget-exceeded"


def test_idempotent_tool_delivery(client):
    valid = token()
    task = create_task(client, valid)
    task_id = task.json()["task_id"]
    payload = {
        "tool": "repository.read",
        "action": "read",
        "idempotency_key": "delivery-123",
    }
    first = client.post(
        f"/tasks/{task_id}/tools/execute",
        headers=auth(valid),
        json=payload,
    )
    second = client.post(
        f"/tasks/{task_id}/tools/execute",
        headers=auth(valid),
        json=payload,
    )
    assert first.status_code == 200
    assert second.status_code == 200
    task_after = client.get(f"/tasks/{task_id}", headers=auth(valid))
    assert task_after.json()["tool_calls"] == 1


def test_policy_engine_error_fails_closed(client):
    valid = token()
    task = create_task(client, valid)
    task_id = task.json()["task_id"]

    app = create_app()
    test_client = TestClient(app)
    app.state.policy.decide = lambda *args: (_ for _ in ()).throw(RuntimeError("down"))

    task = test_client.post(
        "/tasks",
        headers=auth(valid),
        json={"agent_id": "agent-123", "name": "Policy unavailable"},
    )
    response = test_client.post(
        f"/tasks/{task.json()['task_id']}/tools/execute",
        headers=auth(valid),
        json={"tool": "repository.read", "action": "read"},
    )
    assert response.status_code == 403
    assert response.json()["detail"]["decision"] == "DENY"
