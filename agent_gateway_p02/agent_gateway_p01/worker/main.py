"""At-least-once, fail-closed integration Worker. Only system.noop is permitted.

All real tool execution remains disabled pending trusted PEP integration.
"""
import json
import logging
import os
import signal
import time
import uuid
from contextlib import contextmanager
from decimal import Decimal

import psycopg
from redis import Redis
from redis.exceptions import ResponseError
from worker.task_context import (
    ExpiredTaskContext,
    InvalidTaskContext,
    TaskContextConfigurationError,
    verify_task_context,
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger('gateway.worker')
DB = os.environ['DATABASE_URL']
REDIS = Redis.from_url(os.environ['REDIS_URL'], decode_responses=True, socket_timeout=10)
STREAM = os.getenv('STREAM_NAME', 'gateway.tasks')
DLQ = STREAM + '.dlq'
GROUP = os.getenv('CONSUMER_GROUP', 'gateway-workers')
CONSUMER = os.getenv('WORKER_ID', str(uuid.uuid4()))
MAX_ATTEMPTS = int(os.getenv('MAX_ATTEMPTS', '3'))
LEASE_SECONDS = max(1, int(os.getenv('EXECUTION_LEASE_SECONDS', '30')))
CLAIM_IDLE_MS = max(0, int(os.getenv('CLAIM_IDLE_MS', '60000')))
CLAIM_COUNT = max(1, int(os.getenv('CLAIM_COUNT', '20')))
STOP = False


def stop(*_):
    global STOP
    STOP = True


@contextmanager
def tx(tenant_id):
    with psycopg.connect(DB) as db:
        db.execute('SELECT set_config(%s,%s,true)', ('app.tenant_id', str(uuid.UUID(str(tenant_id)))))
        yield db


def audit(db, tenant, task, action, execution, context_jti=None):
    db.execute('INSERT INTO security_audit(tenant_id,task_id,action,metadata) VALUES (%s,%s,%s,%s)',
               (tenant, task, action, json.dumps({'execution_id':str(execution),'context_jti':context_jti})))


def enqueue(db, tenant, task, execution, event_type='execution.ready'):
    db.execute('INSERT INTO outbox_events(tenant_id,task_id,event_type,payload) VALUES (%s,%s,%s,%s)',
               (tenant,task,event_type,json.dumps({'execution_id':str(execution)})))


def reserve(db, tenant, task, execution, cost):
    """Single-row atomic CAS, within the same transaction as execution state change."""
    row = db.execute('''UPDATE tasks SET used_tool_calls=used_tool_calls+1,
        budget_reserved=budget_reserved+%s, updated_at=now()
        WHERE tenant_id=%s AND id=%s AND status IN ('PENDING','QUEUED','RUNNING')
        AND cancel_requested_at IS NULL AND used_tool_calls < max_tool_calls
        AND budget_reserved+budget_spent+%s<=budget_limit RETURNING id''',
        (cost,tenant,task,cost)).fetchone()
    if row is None:
        return False
    db.execute('INSERT INTO budget_reservations(tenant_id,execution_id,amount,status) VALUES (%s,%s,%s,%s)',
               (tenant,execution,cost,'RESERVED'))
    db.execute('UPDATE tool_executions SET reserved_cost=%s WHERE tenant_id=%s AND id=%s', (cost,tenant,execution))
    return True


def release(db, tenant, task, execution, cost, success):
    db.execute('''UPDATE tasks SET budget_reserved=budget_reserved-%s,
        budget_spent=budget_spent+%s,updated_at=now() WHERE tenant_id=%s AND id=%s''',
        (cost,cost if success else Decimal('0'),tenant,task))
    db.execute('UPDATE budget_reservations SET status=%s WHERE tenant_id=%s AND execution_id=%s',
               ('SETTLED' if success else 'RELEASED',tenant,execution))


class InvalidToolArguments(ValueError):
    pass


class StaleExecutionLease(RuntimeError):
    pass


def acquire_execution_lease(tenant_id, task_id, execution_id, worker_id=None):
    tenant = str(uuid.UUID(str(tenant_id)))
    task = str(uuid.UUID(str(task_id)))
    execution = str(uuid.UUID(str(execution_id)))
    owner = worker_id or CONSUMER
    with tx(tenant) as db:
        row = db.execute('''UPDATE tool_executions SET status='RUNNING',lease_owner=%s,
                lease_until=now()+(interval '1 second' * %s),fencing_token=fencing_token+1,
                attempt_count=attempt_count+1
            WHERE tenant_id=%s AND task_id=%s AND id=%s AND status IN ('PENDING','RUNNING')
              AND (lease_until IS NULL OR lease_until<=now())
            RETURNING fencing_token''',
            (owner,LEASE_SECONDS,tenant,task,execution)).fetchone()
        if row:
            return int(row[0])
        current = db.execute('''SELECT status,lease_until>now() FROM tool_executions
            WHERE tenant_id=%s AND task_id=%s AND id=%s''',(tenant,task,execution)).fetchone()
        if current is None:
            raise ValueError('Unknown execution / tenant')
        if current[0] in ('SUCCEEDED','DENIED','CANCELLED','FAILED'):
            return None
        return None


def release_execution_lease(tenant_id, task_id, execution_id, owner, token):
    with tx(tenant_id) as db:
        row = db.execute('''UPDATE tool_executions
            SET status='PENDING',lease_owner=NULL,lease_until=NULL
            WHERE tenant_id=%s AND task_id=%s AND id=%s AND status='RUNNING'
              AND lease_owner=%s AND fencing_token=%s
            RETURNING id''',
            (tenant_id,task_id,execution_id,owner,token)).fetchone()
        return row is not None


def finalize_execution(db, tenant, task, execution, owner, token, outcome, result):
    row = db.execute('''UPDATE tool_executions SET status=%s,completed_at=now(),result=%s::jsonb,
            lease_owner=NULL,lease_until=NULL
        WHERE tenant_id=%s AND task_id=%s AND id=%s AND status='RUNNING'
          AND lease_owner=%s AND fencing_token=%s AND lease_until>now()
        RETURNING id''',
        (outcome,json.dumps(result) if result is not None else None,tenant,task,execution,owner,token)).fetchone()
    return row is not None


def validate_tool_request(tool, request_payload):
    if tool == 'system.noop':
        return None
    if tool != 'math.add':
        raise InvalidToolArguments('No handler is registered for this tool')
    arguments = request_payload.get('arguments') if isinstance(request_payload, dict) else None
    if not isinstance(arguments, dict) or set(arguments) != {'left', 'right'}:
        raise InvalidToolArguments('math.add requires exactly left and right')
    values = []
    for name in ('left', 'right'):
        value = arguments[name]
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise InvalidToolArguments('math.add arguments must be finite numbers')
        try:
            number = Decimal(str(value))
        except Exception:
            raise InvalidToolArguments('math.add arguments must be finite numbers') from None
        if not number.is_finite():
            raise InvalidToolArguments('math.add arguments must be finite numbers')
        values.append(number)
    return tuple(values)


def execute_tool(tool, prepared):
    if tool == 'system.noop':
        return {'ok': True}
    if tool == 'math.add' and isinstance(prepared, tuple) and len(prepared) == 2:
        return {'sum': str(prepared[0] + prepared[1])}
    raise InvalidToolArguments('No executable handler for validated tool')


def process(fields, worker_id=None):
    tenant, task, execution = (str(uuid.UUID(fields[k])) for k in ('tenant_id','task_id','execution_id'))
    owner = worker_id or CONSUMER
    fencing_token = acquire_execution_lease(tenant,task,execution,owner)
    if fencing_token is None:
        with tx(tenant) as db:
            row = db.execute('SELECT status FROM tool_executions WHERE tenant_id=%s AND task_id=%s AND id=%s',
                             (tenant,task,execution)).fetchone()
        if row is None:
            raise ValueError('Unknown execution / tenant')
        return 'terminal' if row[0] in ('SUCCEEDED','DENIED','CANCELLED','FAILED') else 'lease-conflict'
    with tx(tenant) as db:
        row = db.execute('''SELECT e.status,e.tool_name,e.attempt_count,e.reserved_cost,
            e.request_payload,e.estimated_cost,
            e.policy_version,e.signed_task_context,e.lease_owner,e.lease_until,e.fencing_token,
            t.status,t.cancel_requested_at,
            p.enabled,p.policy_version,t.agent_id FROM tool_executions e
            JOIN tasks t ON t.id=e.task_id AND t.tenant_id=e.tenant_id
            LEFT JOIN tenant_tool_policies p ON p.tenant_id=e.tenant_id AND p.tool_name=e.tool_name
            WHERE e.tenant_id=%s AND e.task_id=%s AND e.id=%s FOR UPDATE OF e,t''',
            (tenant,task,execution)).fetchone()
        if row is None:
            raise ValueError('Unknown execution / tenant')
        status, tool, attempts, cost, request_payload, estimated_cost, execution_policy, stored_context, lease_owner, lease_until, current_token, task_status, cancelled, policy_enabled, current_policy, task_agent = row
        if status in ('SUCCEEDED','DENIED','CANCELLED','FAILED'):
            return 'terminal'
        if status == 'RETRY_WAIT':
            return 'waiting'
        if status != 'RUNNING' or lease_owner != owner or current_token != fencing_token or lease_until is None:
            raise ValueError('Execution requires reconciliation')
        try:
            context = verify_task_context(stored_context, tenant, task, execution)
        except (TaskContextConfigurationError, ExpiredTaskContext) as exc:
            exc.execution_lease = (tenant, task, execution, owner, fencing_token)
            raise
        except InvalidTaskContext:
            if not finalize_execution(db,tenant,task,execution,owner,fencing_token,'DENIED',None):
                raise StaleExecutionLease('Execution lease expired before denial commit')
            audit(db,tenant,task,'worker.context_denied',execution)
            return 'DENIED'
        if cancelled or task_status == 'CANCEL_REQUESTED':
            outcome = 'CANCELLED'
        elif (
            context['agent_id'] != str(task_agent)
            or context['policy_version'] != execution_policy
            or current_policy != execution_policy
            or policy_enabled is not True
            or 'tools:execute' not in context['permissions']
            or f'tool:{tool}' not in context['permissions']
            or tool not in context['allowed_tools']
        ):
            outcome = 'DENIED'
        elif tool not in {'system.noop', 'math.add'}:
            outcome = 'DENIED'
        else:
            outcome = 'SUCCEEDED'
        result = None
        if outcome == 'SUCCEEDED':
            try:
                prepared = validate_tool_request(tool, request_payload)
            except InvalidToolArguments:
                outcome = 'DENIED'
            else:
                if not reserve(db,tenant,task,execution,estimated_cost):
                    outcome = 'DENIED'
                else:
                    result = execute_tool(tool, prepared)
                    release(db,tenant,task,execution,estimated_cost,True)
        if not finalize_execution(db,tenant,task,execution,owner,fencing_token,outcome,result):
            raise StaleExecutionLease('Execution lease expired before result commit')
        audit(db,tenant,task,'worker.'+outcome.lower(),execution,context['jti'])
    return outcome


def record_failure(fields, error):
    tenant, task, execution = (str(uuid.UUID(fields[k])) for k in ('tenant_id','task_id','execution_id'))
    with tx(tenant) as db:
        row = db.execute('''SELECT status,attempt_count,lease_owner,lease_until,fencing_token
            FROM tool_executions WHERE tenant_id=%s AND task_id=%s AND id=%s FOR UPDATE''',
                         (tenant,task,execution)).fetchone()
        if row is None:
            raise ValueError('Unknown execution')
        status, attempts, owner, lease_until, token = row
        if status in ('SUCCEEDED','DENIED','CANCELLED','FAILED'):
            return False
        if status != 'RUNNING' or owner != CONSUMER or lease_until is None:
            return False
        exhausted = attempts >= MAX_ATTEMPTS
        db.execute('''UPDATE tool_executions SET status=%s,attempt_count=%s,
            last_error=%s,next_attempt_at=CASE WHEN %s THEN NULL ELSE now()+(interval '1 second' * %s) END,
            lease_owner=NULL,lease_until=NULL
            WHERE tenant_id=%s AND task_id=%s AND id=%s AND status='RUNNING'
              AND lease_owner=%s AND fencing_token=%s AND lease_until>now()
            RETURNING id''',
            ('FAILED' if exhausted else 'RETRY_WAIT', attempts, type(error).__name__, exhausted,
             min(300,2**min(attempts,8)),tenant,task,execution,CONSUMER,token)).fetchone()
        if row is None:
            return False
        audit(db,tenant,task,'worker.failed' if exhausted else 'worker.retry',execution)
        if exhausted:
            enqueue(db,tenant,task,execution,'execution.dead')
    return exhausted


def reschedule_due(tenants):
    for tenant in tenants:
        with tx(tenant) as db:
            rows=db.execute('''SELECT id,task_id FROM tool_executions WHERE tenant_id=%s
                AND status='RETRY_WAIT' AND next_attempt_at<=now()
                FOR UPDATE SKIP LOCKED LIMIT 20''',(tenant,)).fetchall()
            for execution,task in rows:
                db.execute("UPDATE tool_executions SET status='PENDING',next_attempt_at=NULL WHERE id=%s AND tenant_id=%s",(execution,tenant))
                enqueue(db,tenant,task,execution)


def _process_entries(entries):
    processed = 0
    for message_id, fields in entries:
        try:
            process(fields)
        except (TaskContextConfigurationError, ExpiredTaskContext) as exc:
            log.exception('Task context is unavailable for safe processing; leave message pending')
            lease = getattr(exc, 'execution_lease', None)
            if lease is not None:
                try:
                    release_execution_lease(*lease)
                except Exception:
                    log.exception('Could not release execution lease; it will expire for recovery')
            continue
        except StaleExecutionLease:
            log.warning('Execution lease lost; leave message pending for recovery')
            continue
        except (ValueError, KeyError) as exc:
            REDIS.xadd(DLQ, {'message_id': message_id, 'reason': type(exc).__name__})
        except Exception as exc:
            log.exception('Worker processing failure')
            try:
                record_failure(fields, exc)
            except Exception:
                log.exception('Cannot persist failure; leave pending for recovery')
                continue
        REDIS.xack(STREAM, GROUP, message_id)
        processed += 1
    return processed


def recover_pending_once():
    _, entries, deleted_ids = REDIS.xautoclaim(
        STREAM,
        GROUP,
        CONSUMER,
        min_idle_time=CLAIM_IDLE_MS,
        start_id='0-0',
        count=CLAIM_COUNT,
    )
    if deleted_ids:
        log.warning('Redis removed %d pending entries before recovery', len(deleted_ids))
    return _process_entries(entries)


def consume_once():
    recovered = recover_pending_once()
    messages = REDIS.xreadgroup(GROUP, CONSUMER, {STREAM: '>'}, count=1, block=1000)
    fresh = 0
    for _, entries in messages:
        fresh += _process_entries(entries)
    return recovered + fresh


def main():
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    try:
        REDIS.xgroup_create(STREAM,GROUP,id='0',mkstream=True)
    except ResponseError as exc:
        if 'BUSYGROUP' not in str(exc):
            raise
    while not STOP:
        try:
            # Tenant registry access is restricted to the service role.
            with psycopg.connect(DB) as db:
                tenants=[r[0] for r in db.execute('SELECT id FROM tenants').fetchall()]
            reschedule_due(tenants)
            consume_once()
        except Exception:
            log.exception('Worker loop failure')
            time.sleep(2)


if __name__ == '__main__':
    main()
