"""Leased, at-least-once PostgreSQL Outbox Publisher for Redis Streams."""
import json
import logging
import os
import random
import signal
import time
import uuid
from contextlib import contextmanager

import psycopg
from redis import Redis

logging.basicConfig(level=logging.INFO)
log = logging.getLogger('gateway.publisher')
DB = os.environ['PUBLISHER_DATABASE_URL']
REDIS = Redis.from_url(os.environ['REDIS_URL'], decode_responses=True, socket_timeout=10)
STREAM = os.getenv('STREAM_NAME', 'gateway.tasks')
DLQ = STREAM + '.dlq'
PUBLISHER_ID = os.getenv('PUBLISHER_ID', str(uuid.uuid4()))
BATCH_SIZE = max(1, int(os.getenv('PUBLISHER_BATCH_SIZE', '100')))
LEASE_SECONDS = max(1, int(os.getenv('PUBLISHER_LEASE_SECONDS', '30')))
MAX_ATTEMPTS = max(1, int(os.getenv('PUBLISHER_MAX_ATTEMPTS', '8')))
RETRY_BASE_SECONDS = max(1, int(os.getenv('PUBLISHER_RETRY_BASE_SECONDS', '1')))
RETRY_MAX_SECONDS = max(RETRY_BASE_SECONDS, int(os.getenv('PUBLISHER_RETRY_MAX_SECONDS', '300')))
STOP = False


def stop(*_):
    global STOP
    STOP = True


@contextmanager
def tx(tenant_id):
    tenant = str(uuid.UUID(str(tenant_id)))
    with psycopg.connect(DB) as db:
        db.execute('SELECT set_config(%s,%s,true)', ('app.tenant_id', tenant))
        yield db


def list_tenants():
    with psycopg.connect(DB) as db:
        return [str(row[0]) for row in db.execute('SELECT id FROM tenants').fetchall()]


def claim_batch(tenant_id, publisher_id=None):
    """Claim and commit rows before network I/O; SKIP LOCKED supports parallel publishers."""
    owner = publisher_id or PUBLISHER_ID
    with tx(tenant_id) as db:
        return db.execute('''WITH candidates AS (
                SELECT id FROM outbox_events
                WHERE tenant_id=%s AND next_attempt_at<=now()
                  AND (status='pending' OR (status='publishing' AND lease_until<now()))
                ORDER BY created_at,id
                LIMIT %s FOR UPDATE SKIP LOCKED
            )
            UPDATE outbox_events AS o
            SET status='publishing', lease_owner=%s,
                lease_until=now()+(interval '1 second' * %s),
                fencing_token=o.fencing_token+1, attempts=o.attempts+1
            FROM candidates AS c
            WHERE o.tenant_id=%s AND o.id=c.id
            RETURNING o.id,o.tenant_id,o.task_id,o.event_type,o.payload,o.attempts,o.fencing_token,o.lease_owner''',
            (tenant_id, BATCH_SIZE, owner, LEASE_SECONDS, tenant_id)).fetchall()


def finalize_published(tenant_id, event_id, fencing_token, message_id, publisher_id=None):
    owner = publisher_id or PUBLISHER_ID
    with tx(tenant_id) as db:
        row = db.execute('''UPDATE outbox_events
            SET status='published',published_at=now(),redis_message_id=%s,
                lease_owner=NULL,lease_until=NULL,last_error=NULL
            WHERE tenant_id=%s AND id=%s AND status='publishing'
              AND lease_owner=%s AND fencing_token=%s AND lease_until>now()
            RETURNING id''',
            (message_id, tenant_id, event_id, owner, fencing_token)).fetchone()
        return row is not None


def _retry_delay(attempt):
    ceiling = min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * (2 ** min(max(attempt - 1, 0), 16)))
    return max(1, random.uniform(0.5, 1.5) * ceiling)


def record_publish_failure(event, error):
    event_id, tenant_id, task_id, event_type, payload, attempts, token, owner = event
    dead = attempts >= MAX_ATTEMPTS
    delay = _retry_delay(attempts)
    with tx(tenant_id) as db:
        row = db.execute('''UPDATE outbox_events
            SET status=%s,next_attempt_at=CASE WHEN %s THEN now() ELSE now()+(interval '1 second' * %s) END,
                lease_owner=NULL,lease_until=NULL,
                last_error=%s
            WHERE tenant_id=%s AND id=%s AND status='publishing'
              AND lease_owner=%s AND fencing_token=%s AND lease_until>now()
            RETURNING status''',
            ('dead' if dead else 'pending', dead, delay, type(error).__name__,
             tenant_id, event_id, owner, token)).fetchone()
        return row is not None and dead


def _publish(event):
    event_id, tenant_id, task_id, event_type, payload, attempts, token, owner = event
    if isinstance(payload, str):
        payload = json.loads(payload)
    execution_id = payload.get('execution_id')
    if not execution_id:
        raise ValueError('Outbox event missing execution_id')
    destination = DLQ if event_type == 'execution.dead' else STREAM
    message_id = REDIS.xadd(destination, {
        'event_id': str(event_id),
        'tenant_id': str(tenant_id),
        'task_id': str(task_id),
        'execution_id': str(execution_id),
    })
    if not finalize_published(tenant_id, event_id, token, message_id, owner):
        log.warning('Outbox lease lost after XADD event_id=%s; duplicate delivery is possible', event_id)
        return False
    return True


def publish_once(tenants=None, publisher_id=None):
    published = 0
    owner = publisher_id or PUBLISHER_ID
    for tenant in tenants if tenants is not None else list_tenants():
        for event in claim_batch(tenant, owner):
            try:
                if _publish(event):
                    published += 1
            except Exception as exc:
                log.exception('Outbox publication failed event_id=%s', event[0])
                try:
                    dead = record_publish_failure(event, exc)
                    if dead:
                        try:
                            REDIS.xadd(DLQ, {
                                'event_id': str(event[0]),
                                'tenant_id': str(event[1]),
                                'task_id': str(event[2]),
                                'execution_id': str(json.loads(event[4]).get('execution_id')),
                                'reason': 'outbox-publish-exhausted',
                            })
                        except Exception:
                            log.exception('Could not publish dead event reference; DB status is durable')
                except Exception:
                    log.exception('Could not persist Outbox retry state; lease expiry enables recovery')
    return published


def main():
    global STOP
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not STOP:
        try:
            if publish_once() == 0:
                time.sleep(1)
        except Exception:
            log.exception('Publisher loop failure')
            time.sleep(2)


if __name__ == '__main__':
    main()
