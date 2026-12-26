"""Fail-closed reference Worker. Only a no-side-effect tool is enabled.

This is a deployable integration skeleton, NOT a production authorization service.
Policy decisions and tool credentials must be provided by a trusted service.
"""
import json
import logging
import os
import signal
import time
import uuid
from contextlib import contextmanager

import psycopg
from redis import Redis
from redis.exceptions import ResponseError

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('gateway.worker')
DB = os.environ['DATABASE_URL']
REDIS = Redis.from_url(os.environ['REDIS_URL'], decode_responses=True, socket_timeout=10)
STREAM = os.getenv('STREAM_NAME', 'gateway.tasks')
GROUP = os.getenv('CONSUMER_GROUP', 'gateway-workers')
CONSUMER = os.getenv('WORKER_ID', str(uuid.uuid4()))
STOP = False


def stop(*_):
    global STOP
    STOP = True


@contextmanager
def tx(tenant_id):
    with psycopg.connect(DB) as conn:
        with conn.transaction():
            conn.execute('SELECT set_config(%s,%s,true)', ('app.tenant_id', str(uuid.UUID(tenant_id))))
            yield conn


def process(fields):
    # Treat queue as untrusted: only UUID references; no embedded authorization.
    tenant_id = str(uuid.UUID(fields['tenant_id']))
    task_id = str(uuid.UUID(fields['task_id']))
    execution_id = str(uuid.UUID(fields['execution_id']))
    with tx(tenant_id) as db:
        row = db.execute('''SELECT e.status,e.tool_name,t.status,t.cancel_requested_at
            FROM tool_executions e JOIN tasks t ON (e.tenant_id=t.tenant_id AND e.task_id=t.id)
            WHERE e.id=%s AND e.task_id=%s AND e.tenant_id=%s FOR UPDATE OF e,t''',
            (execution_id,task_id,tenant_id)).fetchone()
        if row is None:
            raise ValueError('Unknown execution or tenant')
        status, tool, task_status, cancelled = row
        if status in ('SUCCEEDED','DENIED','CANCELLED'):
            return
        if status != 'PENDING':
            raise ValueError('Non-retryable execution state requires reconciliation')
        # FAIL CLOSED: real tools require trusted policy evaluation, not a queue claim.
        if cancelled or task_status == 'CANCEL_REQUESTED':
            result = 'CANCELLED'
        elif tool != 'system.noop':
            result = 'DENIED'
        else:
            result = 'SUCCEEDED'
        db.execute('UPDATE tool_executions SET status=%s,completed_at=now() WHERE id=%s AND tenant_id=%s', (result,execution_id,tenant_id))
        db.execute('INSERT INTO security_audit(tenant_id,task_id,action,metadata) VALUES (%s,%s,%s,%s)',
                   (tenant_id,task_id,'worker.execution.'+result.lower(),json.dumps({'execution_id':execution_id})))


def publish_outbox():
    # At-least-once: crash between XADD and mark-published creates duplicates.
    # Do not publish arbitrary untrusted payload as executable instructions.
    with psycopg.connect(DB) as conn:
        # Publisher is a separate privileged component in production; tenant-specific
        # polling is deliberately not implemented with this runtime RLS role.
        pass


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        REDIS.xgroup_create(STREAM, GROUP, id='0', mkstream=True)
    except ResponseError as exc:
        if 'BUSYGROUP' not in str(exc):
            raise
    while not STOP:
        try:
            entries = REDIS.xreadgroup(GROUP, CONSUMER, {STREAM:'>'}, count=1, block=1000)
            for _, messages in entries:
                for message_id, fields in messages:
                    try:
                        process(fields)
                    except Exception:
                        log.exception('Execution failed; message remains pending: %s', message_id)
                        continue
                    REDIS.xack(STREAM,GROUP,message_id)
        except Exception:
            log.exception('Worker loop failure')
            time.sleep(2)


if __name__ == '__main__':
    main()
