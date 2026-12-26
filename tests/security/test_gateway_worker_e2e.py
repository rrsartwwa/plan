from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
import uuid

import jwt
import psycopg
import pytest
from fastapi.testclient import TestClient

from agent_gateway.main import create_app
from context_helper import TEST_KEY_ID
from publisher import main as publisher
from worker import main as worker


ADMIN_DSN = os.getenv('RLS_ADMIN_DSN')
GATEWAY_DSN = os.getenv('GATEWAY_DATABASE_URL')
pytestmark = pytest.mark.skipif(not ADMIN_DSN or not GATEWAY_DSN, reason='Requires the Compose integration profile')


def test_fastapi_admission_outbox_worker_and_result(monkeypatch):
    tenant, agent = str(uuid.uuid4()), str(uuid.uuid4())
    monkeypatch.setenv('JWT_SECRET', 'gateway-e2e-secret-must-be-at-least-32-bytes')
    monkeypatch.setenv('JWT_ISSUER', 'gateway-e2e')
    monkeypatch.setenv('JWT_AUDIENCE', 'gateway-api-e2e')
    monkeypatch.setenv('TASK_CONTEXT_ISSUER', 'agent-gateway-test')
    monkeypatch.setenv('TASK_CONTEXT_AUDIENCE', 'agent-worker-test')
    monkeypatch.setenv('TASK_CONTEXT_KEY_ID', TEST_KEY_ID)
    monkeypatch.setenv('AGENT_MAX_TOOL_CALLS', '1')
    monkeypatch.setenv('AGENT_MAX_BUDGET_USD', '0.001')

    with psycopg.connect(ADMIN_DSN) as admin:
        admin.execute('INSERT INTO tenants(id,name) VALUES (%s,%s)', (tenant, 'gateway-e2e'))
        admin.execute('INSERT INTO agents(id,tenant_id,name) VALUES (%s,%s,%s)', (agent, tenant, 'e2e-agent'))
        admin.execute(
            'INSERT INTO tenant_tool_policies(tenant_id,tool_name,policy_version,enabled) VALUES (%s,%s,%s,true)',
            (tenant, 'math.add', 'e2e-v1'),
        )
        admin.commit()

    def user_token(token_tenant, token_agent, permissions):
        return jwt.encode(
            {
                'sub': 'e2e-user',
                'tenant_id': token_tenant,
                'agent_id': token_agent,
                'permissions': permissions,
                'roles': [],
                'iss': 'gateway-e2e',
                'aud': 'gateway-api-e2e',
                'iat': datetime.now(timezone.utc),
                'exp': datetime.now(timezone.utc) + timedelta(minutes=5),
            },
            os.environ['JWT_SECRET'],
            algorithm='HS256',
        )

    token = user_token(tenant, agent, ['tools:execute', 'tool:math.add'])
    client = TestClient(create_app())
    stream = f'gateway.e2e.{tenant}'
    group = f'gateway.e2e-workers.{tenant}'
    monkeypatch.setattr(worker, 'STREAM', stream)
    monkeypatch.setattr(worker, 'DLQ', stream + '.dlq')
    monkeypatch.setattr(worker, 'GROUP', group)
    monkeypatch.setattr(publisher, 'STREAM', stream)
    monkeypatch.setattr(publisher, 'DLQ', stream + '.dlq')
    worker.REDIS.xgroup_create(stream, group, id='0', mkstream=True)
    headers = {'Authorization': f'Bearer {token}'}
    created_task_id = None
    try:
        assert client.get('/health/ready').status_code == 200
        task_response = client.post(
            '/tasks',
            headers=headers,
            json={'agent_id': agent, 'name': 'Sum request', 'idempotency_key': 'task-e2e-1'},
        )
        assert task_response.status_code == 201
        task_id = task_response.json()['task_id']
        created_task_id = task_id

        duplicate_task = client.post(
            '/tasks',
            headers=headers,
            json={'agent_id': agent, 'name': 'Sum request', 'idempotency_key': 'task-e2e-1'},
        )
        assert duplicate_task.status_code == 201
        assert duplicate_task.json()['task_id'] == task_id

        foreign_headers = {
            'Authorization': f"Bearer {user_token(str(uuid.uuid4()), str(uuid.uuid4()), ['tools:execute', 'tool:math.add'])}"
        }
        assert client.get(f'/tasks/{task_id}', headers=foreign_headers).status_code == 404

        request_body = {
            'tool': 'math.add',
            'action': 'add',
            'arguments': {'left': 19, 'right': 23},
            'cost_usd': 0.001,
            'idempotency_key': 'sum-e2e-1',
        }
        no_tool_permission = user_token(tenant, agent, ['tools:execute'])
        denied = client.post(
            f'/tasks/{task_id}/tools/execute',
            headers={'Authorization': f'Bearer {no_tool_permission}'},
            json=request_body,
        )
        assert denied.status_code == 403
        admitted = client.post(f'/tasks/{task_id}/tools/execute', headers=headers, json=request_body)
        assert admitted.status_code == 200
        execution_id = admitted.json()['execution_id']

        conflicting_payload = {**request_body, 'arguments': {'left': 20, 'right': 23}}
        assert client.post(
            f'/tasks/{task_id}/tools/execute', headers=headers, json=conflicting_payload,
        ).status_code == 409

        duplicate = client.post(f'/tasks/{task_id}/tools/execute', headers=headers, json=request_body)
        assert duplicate.status_code == 200
        assert duplicate.json()['execution_id'] == execution_id

        assert publisher.publish_once([tenant]) == 1
        published = worker.REDIS.xrevrange(stream, count=1)
        assert published[0][1]['execution_id'] == execution_id
        assert 'task_context' not in published[0][1]
        assert worker.consume_once() == 1
        assert worker.REDIS.xpending(stream, group)['pending'] == 0

        result = client.get(f'/tasks/{task_id}/executions/{execution_id}', headers=headers)
        assert result.status_code == 200
        assert result.json()['status'] == 'SUCCEEDED'
        assert result.json()['result'] == {'sum': '42'}
        replay_after_settlement = client.post(f'/tasks/{task_id}/tools/execute', headers=headers, json=request_body)
        assert replay_after_settlement.status_code == 200
        assert replay_after_settlement.json()['execution_id'] == execution_id

        with psycopg.connect(ADMIN_DSN) as admin:
            admin.execute('UPDATE tenant_tool_policies SET enabled=false WHERE tenant_id=%s AND tool_name=%s', (tenant, 'math.add'))
        revoked = client.post(
            f'/tasks/{task_id}/tools/execute',
            headers=headers,
            json={**request_body, 'idempotency_key': 'sum-after-revoke'},
        )
        assert revoked.status_code == 403

        with psycopg.connect(GATEWAY_DSN) as db:
            db.execute("SELECT set_config('app.tenant_id',%s,true)", (tenant,))
            used, spent = db.execute(
                'SELECT used_tool_calls,budget_spent FROM tasks WHERE tenant_id=%s AND id=%s',
                (tenant, task_id),
            ).fetchone()
            assert (used, spent) == (1, Decimal('0.001'))
            assert db.execute(
                'SELECT count(*) FROM tool_executions WHERE tenant_id=%s AND task_id=%s',
                (tenant, task_id),
            ).fetchone()[0] == 1
    finally:
        worker.REDIS.delete(stream, stream + '.dlq')
        if created_task_id:
            with psycopg.connect(ADMIN_DSN) as admin:
                admin.execute('DELETE FROM security_audit WHERE tenant_id=%s', (tenant,))
                admin.execute('DELETE FROM outbox_events WHERE tenant_id=%s', (tenant,))
                admin.execute('DELETE FROM budget_reservations WHERE tenant_id=%s', (tenant,))
                admin.execute('DELETE FROM tool_executions WHERE tenant_id=%s', (tenant,))
                admin.execute('DELETE FROM tasks WHERE tenant_id=%s', (tenant,))
                admin.execute('DELETE FROM tenant_tool_policies WHERE tenant_id=%s', (tenant,))
                admin.execute('DELETE FROM agents WHERE tenant_id=%s', (tenant,))
                admin.execute('DELETE FROM tenants WHERE id=%s', (tenant,))
