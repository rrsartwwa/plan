"""Real PostgreSQL + Redis integration tests; run with Docker Compose test profile."""
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
import pytest
import psycopg
from redis import Redis
from context_helper import create_context
from publisher import main as publisher
from worker import main as worker
from worker.task_context import ExpiredTaskContext, InvalidTaskContext

pytestmark = pytest.mark.skipif(not os.getenv('RLS_ADMIN_DSN'),reason='Requires compose')

@pytest.fixture
def scenario():
    tenant,agent,task,execution= [uuid.uuid4() for _ in range(4)]
    signed_context=create_context(tenant,task,execution,agent_id=agent)
    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as db:
        db.execute('INSERT INTO tenants(id,name) VALUES (%s,%s)',(tenant,'e2e'))
        db.execute('INSERT INTO agents(id,tenant_id,name) VALUES (%s,%s,%s)',(agent,tenant,'agent'))
        db.execute('INSERT INTO tasks(id,tenant_id,agent_id,max_tool_calls,budget_limit) VALUES (%s,%s,%s,1,0.001)',(task,tenant,agent))
        db.execute('INSERT INTO tenant_tool_policies(tenant_id,tool_name,policy_version,enabled) VALUES (%s,%s,%s,true)',(tenant,'system.noop','p0'))
        db.execute('INSERT INTO tool_executions(id,tenant_id,task_id,tool_name,idempotency_key,request_hash,policy_version,signed_task_context) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',(execution,tenant,task,'system.noop',str(execution),'hash','p0',signed_context))
        db.commit()
        try:
            yield str(tenant),str(agent),str(task),str(execution),signed_context
        finally:
            db.execute('DELETE FROM security_audit WHERE tenant_id=%s',(tenant,))
            db.execute('DELETE FROM outbox_events WHERE tenant_id=%s',(tenant,))
            db.execute('DELETE FROM budget_reservations WHERE tenant_id=%s',(tenant,))
            db.execute('DELETE FROM execution_attempts WHERE tenant_id=%s',(tenant,))
            db.execute('DELETE FROM tool_executions WHERE tenant_id=%s',(tenant,))
            db.execute('DELETE FROM tenant_tool_policies WHERE tenant_id=%s',(tenant,))
            db.execute('DELETE FROM tasks WHERE tenant_id=%s',(tenant,))
            db.execute('DELETE FROM agents WHERE tenant_id=%s',(tenant,))
            db.execute('DELETE FROM tenants WHERE id=%s',(tenant,))
            db.commit()

def test_atomic_budget_and_duplicate(scenario):
    tenant,_,task,execution,context=scenario
    event=dict(tenant_id=tenant,task_id=task,execution_id=execution)
    assert worker.process(event)=='SUCCEEDED'
    assert worker.process(event)=='terminal'
    with worker.tx(tenant) as db:
        used,reserved,spent=db.execute('SELECT used_tool_calls,budget_reserved,budget_spent FROM tasks WHERE id=%s',(task,)).fetchone()
        assert (used,reserved,spent)==(1,0,worker.Decimal('0.001'))
        assert db.execute('SELECT count(*) FROM budget_reservations WHERE execution_id=%s',(execution,)).fetchone()[0]==1

def test_outbox_to_redis_and_consume(scenario):
    tenant,_,task,execution,context=scenario
    with worker.tx(tenant) as db:
        worker.enqueue(db,tenant,task,execution)
    assert publisher.publish_once([tenant])==1
    published=worker.REDIS.xrevrange(worker.STREAM,count=1)
    assert published[0][1]['execution_id']==execution
    assert 'task_context' not in published[0][1]
    # Replaying the same task must not increase budget.
    event=dict(tenant_id=tenant,task_id=task,execution_id=execution)
    assert worker.process(event)=='SUCCEEDED'
    assert worker.process(event)=='terminal'
    assert publisher.publish_once([tenant])==0

def test_retry_to_dlq(scenario):
    tenant,_,task,execution,context=scenario
    event=dict(tenant_id=tenant,task_id=task,execution_id=execution)
    for _ in range(worker.MAX_ATTEMPTS):
        with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as admin:
            admin.execute("UPDATE tool_executions SET status='PENDING',next_attempt_at=now() WHERE tenant_id=%s AND id=%s",(tenant,execution))
        assert worker.acquire_execution_lease(tenant,task,execution,worker.CONSUMER) is not None
        worker.record_failure(event,RuntimeError('synthetic'))
    assert publisher.publish_once([tenant])==1
    with worker.tx(tenant) as db:
        assert db.execute('SELECT status FROM tool_executions WHERE id=%s',(execution,)).fetchone()[0]=='FAILED'
    assert worker.REDIS.xlen(worker.DLQ)>0

def test_publisher_active_lease_and_stale_fencing(scenario):
    tenant,_,task,execution,_=scenario
    with worker.tx(tenant) as db:
        worker.enqueue(db,tenant,task,execution)

    publisher_ids=['publisher-a','publisher-b']
    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts=list(executor.map(lambda owner: (owner,publisher.claim_batch(tenant,owner)),publisher_ids))
    winners=[(owner,batch[0]) for owner,batch in attempts if batch]
    assert len(winners)==1
    first_owner,first_event=winners[0]
    second_owner=next(owner for owner in publisher_ids if owner!=first_owner)
    event_id=first_event[0]
    first_token=first_event[6]

    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as admin:
        admin.execute('UPDATE outbox_events SET lease_until=now()-interval \'1 second\' WHERE id=%s',(event_id,))

    second=publisher.claim_batch(tenant,second_owner)
    assert len(second)==1
    second_token=second[0][6]
    assert second_token>first_token
    assert not publisher.finalize_published(tenant,event_id,first_token,'1-0',first_owner)
    assert publisher.finalize_published(tenant,event_id,second_token,'2-0',second_owner)
    with publisher.tx(tenant) as db:
        status,owner,token=db.execute('SELECT status,lease_owner,fencing_token FROM outbox_events WHERE id=%s',(event_id,)).fetchone()
        assert (status,owner,token)==('published',None,second_token)

def test_publisher_recovers_after_redis_outage(scenario,monkeypatch):
    tenant,_,task,execution,_=scenario
    stream=f'{publisher.STREAM}.outage.{uuid.uuid4().hex}'
    monkeypatch.setattr(publisher,'STREAM',stream)
    monkeypatch.setattr(publisher,'DLQ',stream+'.dlq')
    with worker.tx(tenant) as db:
        worker.enqueue(db,tenant,task,execution)
    real_xadd=publisher.REDIS.xadd
    monkeypatch.setattr(publisher.REDIS,'xadd',lambda *args,**kwargs: (_ for _ in ()).throw(ConnectionError('redis unavailable')))

    assert publisher.publish_once([tenant])==0
    with publisher.tx(tenant) as db:
        event_id,status,attempts,owner=db.execute('SELECT id,status,attempts,lease_owner FROM outbox_events WHERE tenant_id=%s ORDER BY created_at DESC LIMIT 1',(tenant,)).fetchone()
        assert (status,attempts,owner)==('pending',1,None)

    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as admin:
        admin.execute('UPDATE outbox_events SET next_attempt_at=now() WHERE id=%s',(event_id,))
    monkeypatch.setattr(publisher.REDIS,'xadd',real_xadd)
    try:
        assert publisher.publish_once([tenant])==1
        with publisher.tx(tenant) as db:
            assert db.execute('SELECT status FROM outbox_events WHERE id=%s',(event_id,)).fetchone()[0]=='published'
    finally:
        publisher.REDIS.delete(stream,stream+'.dlq')

def test_execution_lease_increments_and_rejects_stale_finalize(scenario):
    tenant,_,task,execution,_=scenario
    worker_ids=['worker-a','worker-b']
    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts=list(executor.map(lambda owner: (owner,worker.acquire_execution_lease(tenant,task,execution,owner)),worker_ids))
    winners=[(owner,token) for owner,token in attempts if token is not None]
    assert len(winners)==1
    owner_a,token_a=winners[0]
    owner_b=next(owner for owner in worker_ids if owner!=owner_a)
    assert token_a==1

    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as admin:
        admin.execute('UPDATE tool_executions SET lease_until=now()-interval \'1 second\' WHERE tenant_id=%s AND id=%s',(tenant,execution))

    token_b=worker.acquire_execution_lease(tenant,task,execution,owner_b)
    assert token_b>token_a
    with worker.tx(tenant) as db:
        assert not worker.finalize_execution(db,tenant,task,execution,owner_a,token_a,'SUCCEEDED',{'sum':'wrong'})
        assert worker.finalize_execution(db,tenant,task,execution,owner_b,token_b,'SUCCEEDED',{'sum':'right'})
    with worker.tx(tenant) as db:
        assert db.execute('SELECT status,result FROM tool_executions WHERE id=%s',(execution,)).fetchone()==('SUCCEEDED',{'sum':'right'})
        assert db.execute('SELECT used_tool_calls FROM tasks WHERE id=%s',(task,)).fetchone()[0]==0

def test_invalid_math_arguments_are_denied_before_budget_reservation(scenario):
    tenant,agent,task,execution,_=scenario
    context=create_context(tenant,task,execution,agent_id=agent,tool='math.add')
    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as admin:
        admin.execute('INSERT INTO tenant_tool_policies(tenant_id,tool_name,policy_version,enabled) VALUES (%s,%s,%s,true)',(tenant,'math.add','p0'))
        admin.execute('''UPDATE tool_executions SET tool_name='math.add',signed_task_context=%s,
            request_payload=%s::jsonb WHERE tenant_id=%s AND id=%s''',
            (context,'{"arguments":{"left":true,"right":2}}',tenant,execution))

    assert worker.process({'tenant_id':tenant,'task_id':task,'execution_id':execution})=='DENIED'
    with worker.tx(tenant) as db:
        calls,reserved,spent=db.execute('SELECT used_tool_calls,budget_reserved,budget_spent FROM tasks WHERE id=%s',(task,)).fetchone()
        assert (calls,reserved,spent)==(0,0,worker.Decimal('0'))

def test_worker_redelivery_respects_active_lease_then_recovers_expired_execution(scenario):
    tenant,_,task,execution,_=scenario
    event={'tenant_id':tenant,'task_id':task,'execution_id':execution}
    token_a=worker.acquire_execution_lease(tenant,task,execution,'worker-a')
    assert token_a==1
    assert worker.process(event)=='lease-conflict'

    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as admin:
        admin.execute('UPDATE tool_executions SET lease_until=now()-interval \'1 second\' WHERE tenant_id=%s AND id=%s',(tenant,execution))

    assert worker.process(event)=='SUCCEEDED'
    with worker.tx(tenant) as db:
        status,token=db.execute('SELECT status,fencing_token FROM tool_executions WHERE id=%s',(execution,)).fetchone()
        used=db.execute('SELECT used_tool_calls FROM tasks WHERE id=%s',(task,)).fetchone()[0]
        assert (status,token,used)==('SUCCEEDED',2,1)

def test_pending_message_is_reclaimed_after_worker_loss(scenario,monkeypatch):
    tenant,_,task,execution,context=scenario
    stream=f'{worker.STREAM}.recovery.{uuid.uuid4().hex}'
    group=f'{worker.GROUP}.recovery.{uuid.uuid4().hex}'
    worker.REDIS.xgroup_create(stream,group,id='0',mkstream=True)
    fields={'tenant_id':tenant,'task_id':task,'execution_id':execution}
    message_id=worker.REDIS.xadd(stream,fields)
    worker.REDIS.xreadgroup(group,'abandoned-worker',{stream:'>'},count=1)
    assert worker.REDIS.xpending(stream,group)['pending']==1

    monkeypatch.setattr(worker,'STREAM',stream)
    monkeypatch.setattr(worker,'GROUP',group)
    monkeypatch.setattr(worker,'CONSUMER','replacement-worker')
    monkeypatch.setattr(worker,'CLAIM_IDLE_MS',0)
    monkeypatch.setattr(worker,'CLAIM_COUNT',5)
    try:
        assert worker.recover_pending_once()==1
        assert worker.REDIS.xpending(stream,group)['pending']==0
        with worker.tx(tenant) as db:
            assert db.execute('SELECT status FROM tool_executions WHERE id=%s',(execution,)).fetchone()[0]=='SUCCEEDED'
    finally:
        worker.REDIS.delete(stream)

def test_reclaim_after_database_commit_does_not_repeat_execution(scenario,monkeypatch):
    tenant,_,task,execution,context=scenario
    stream=f'{worker.STREAM}.commit-gap.{uuid.uuid4().hex}'
    group=f'{worker.GROUP}.commit-gap.{uuid.uuid4().hex}'
    worker.REDIS.xgroup_create(stream,group,id='0',mkstream=True)
    fields={'tenant_id':tenant,'task_id':task,'execution_id':execution}
    worker.REDIS.xadd(stream,fields)
    worker.REDIS.xreadgroup(group,'crashed-after-commit',{stream:'>'},count=1)
    assert worker.process(fields)=='SUCCEEDED'

    monkeypatch.setattr(worker,'STREAM',stream)
    monkeypatch.setattr(worker,'GROUP',group)
    monkeypatch.setattr(worker,'CONSUMER','replacement-worker')
    monkeypatch.setattr(worker,'CLAIM_IDLE_MS',0)
    monkeypatch.setattr(worker,'CLAIM_COUNT',5)
    try:
        assert worker.recover_pending_once()==1
        assert worker.REDIS.xpending(stream,group)['pending']==0
        with worker.tx(tenant) as db:
            calls,spent=db.execute('SELECT used_tool_calls,budget_spent FROM tasks WHERE id=%s',(task,)).fetchone()
            assert (calls,spent)==(1,worker.Decimal('0.001'))
    finally:
        worker.REDIS.delete(stream)

def test_worker_rejects_forged_tenant_context(scenario):
    tenant,_,_,_,_=scenario
    other_tenant,agent,task,execution=[uuid.uuid4() for _ in range(4)]
    admin_dsn=os.environ['RLS_ADMIN_DSN']
    with psycopg.connect(admin_dsn) as db:
        db.execute('INSERT INTO tenants(id,name) VALUES (%s,%s)',(other_tenant,'forged-tenant'))
        db.execute('INSERT INTO agents(id,tenant_id,name) VALUES (%s,%s,%s)',(agent,other_tenant,'agent'))
        db.execute('INSERT INTO tasks(id,tenant_id,agent_id,max_tool_calls,budget_limit) VALUES (%s,%s,%s,1,1)',(task,other_tenant,agent))
        db.execute('INSERT INTO tenant_tool_policies(tenant_id,tool_name,policy_version,enabled) VALUES (%s,%s,%s,true)',(other_tenant,'system.noop','p0'))
        context=create_context(other_tenant,task,execution,agent_id=agent)
        db.execute('INSERT INTO tool_executions(id,tenant_id,task_id,tool_name,idempotency_key,request_hash,policy_version,signed_task_context) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',(execution,other_tenant,task,'system.noop',str(execution),'hash','p0',context))
        db.commit()
        try:
            with pytest.raises(ValueError,match='Unknown execution / tenant'):
                worker.process({'tenant_id':tenant,'task_id':str(task),'execution_id':str(execution)})
        finally:
            db.execute('DELETE FROM tool_executions WHERE tenant_id=%s',(other_tenant,))
            db.execute('DELETE FROM tenant_tool_policies WHERE tenant_id=%s',(other_tenant,))
            db.execute('DELETE FROM tasks WHERE tenant_id=%s',(other_tenant,))
            db.execute('DELETE FROM agents WHERE tenant_id=%s',(other_tenant,))
            db.execute('DELETE FROM tenants WHERE id=%s',(other_tenant,))

def test_concurrent_executions_do_not_exceed_task_budget(scenario):
    tenant,agent,task,first_execution,first_context=scenario
    second_execution=uuid.uuid4()
    second_context=create_context(tenant,task,second_execution,agent_id=agent)
    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as db:
        db.execute('INSERT INTO tool_executions(id,tenant_id,task_id,tool_name,idempotency_key,request_hash,policy_version,signed_task_context) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',(second_execution,tenant,task,'system.noop',str(second_execution),'hash-2','p0',second_context))
    events=[
        {'tenant_id':tenant,'task_id':task,'execution_id':str(first_execution)},
        {'tenant_id':tenant,'task_id':task,'execution_id':str(second_execution)},
    ]
    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes=list(executor.map(worker.process,events))
    assert sorted(outcomes)==['DENIED','SUCCEEDED']
    with worker.tx(tenant) as db:
        used,reserved,spent=db.execute('SELECT used_tool_calls,budget_reserved,budget_spent FROM tasks WHERE id=%s',(task,)).fetchone()
        assert (used,reserved,spent)==(1,0,worker.Decimal('0.001'))
        assert db.execute('''SELECT count(*) FROM budget_reservations r
            JOIN tool_executions e ON e.tenant_id=r.tenant_id AND e.id=r.execution_id
            WHERE r.tenant_id=%s AND e.task_id=%s''',(tenant,task)).fetchone()[0]==1

def test_revoked_tool_policy_blocks_previously_signed_context(scenario):
    tenant,_,task,execution,context=scenario
    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as db:
        db.execute('UPDATE tenant_tool_policies SET enabled=false WHERE tenant_id=%s AND tool_name=%s',(tenant,'system.noop'))

    assert worker.process({'tenant_id':tenant,'task_id':task,'execution_id':execution})=='DENIED'
    with worker.tx(tenant) as db:
        calls,spent=db.execute('SELECT used_tool_calls,budget_spent FROM tasks WHERE id=%s',(task,)).fetchone()
        assert (calls,spent)==(0,worker.Decimal('0'))

def test_execution_context_must_match_persisted_token(scenario):
    tenant,agent,task,execution,_=scenario
    substituted=create_context(tenant,task,execution,agent_id=agent)
    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as db:
        db.execute('UPDATE tool_executions SET signed_task_context=%s WHERE tenant_id=%s AND id=%s',(substituted+'tampered',tenant,execution))

    assert worker.process({'tenant_id':tenant,'task_id':task,'execution_id':execution})=='DENIED'
    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as db:
        assert db.execute('SELECT status FROM tool_executions WHERE id=%s',(execution,)).fetchone()[0]=='DENIED'
        assert db.execute("SELECT count(*) FROM security_audit WHERE task_id=%s AND action='worker.context_denied'",(task,)).fetchone()[0]==1

def test_real_tool_remains_denied_without_implemented_handler(scenario):
    tenant,agent,task,_,_=scenario
    execution=uuid.uuid4()
    tool='repository.read'
    context=create_context(tenant,task,execution,agent_id=agent,tool=tool)
    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as db:
        db.execute('INSERT INTO tenant_tool_policies(tenant_id,tool_name,policy_version,enabled) VALUES (%s,%s,%s,true)',(tenant,tool,'p0'))
        db.execute('INSERT INTO tool_executions(id,tenant_id,task_id,tool_name,idempotency_key,request_hash,policy_version,signed_task_context) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',(execution,tenant,task,tool,str(execution),'hash-real-tool','p0',context))

    outcome=worker.process({'tenant_id':tenant,'task_id':task,'execution_id':str(execution)})

    assert outcome=='DENIED'
    with worker.tx(tenant) as db:
        assert db.execute('SELECT status FROM tool_executions WHERE id=%s',(execution,)).fetchone()[0]=='DENIED'
        assert db.execute('SELECT used_tool_calls FROM tasks WHERE id=%s',(task,)).fetchone()[0]==0

def test_expired_context_stays_pending_until_gateway_reissues_it(scenario,monkeypatch):
    tenant,agent,task,execution,_=scenario
    expired=create_context(tenant,task,execution,agent_id=agent,now=1)
    refreshed=create_context(tenant,task,execution,agent_id=agent)
    with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as db:
        db.execute('UPDATE tool_executions SET signed_task_context=%s WHERE tenant_id=%s AND id=%s',(expired,tenant,execution))

    stream=f'{worker.STREAM}.expired-context.{uuid.uuid4().hex}'
    group=f'{worker.GROUP}.expired-context.{uuid.uuid4().hex}'
    worker.REDIS.xgroup_create(stream,group,id='0',mkstream=True)
    worker.REDIS.xadd(stream,{'tenant_id':tenant,'task_id':task,'execution_id':execution})
    worker.REDIS.xreadgroup(group,'expired-worker',{stream:'>'},count=1)
    monkeypatch.setattr(worker,'STREAM',stream)
    monkeypatch.setattr(worker,'GROUP',group)
    monkeypatch.setattr(worker,'CONSUMER','replacement-worker')
    monkeypatch.setattr(worker,'CLAIM_IDLE_MS',0)
    monkeypatch.setattr(worker,'CLAIM_COUNT',5)
    try:
        assert worker.recover_pending_once()==0
        assert worker.REDIS.xpending(stream,group)['pending']==1
        with psycopg.connect(os.environ['RLS_ADMIN_DSN']) as db:
            db.execute('UPDATE tool_executions SET signed_task_context=%s WHERE tenant_id=%s AND id=%s',(refreshed,tenant,execution))
        assert worker.recover_pending_once()==1
        assert worker.REDIS.xpending(stream,group)['pending']==0
        with worker.tx(tenant) as db:
            assert db.execute('SELECT status FROM tool_executions WHERE id=%s',(execution,)).fetchone()[0]=='SUCCEEDED'
    finally:
        worker.REDIS.delete(stream)

def test_missing_verification_key_leaves_message_pending(scenario,monkeypatch):
    tenant,_,task,execution,_=scenario
    stream=f'{worker.STREAM}.missing-key.{uuid.uuid4().hex}'
    group=f'{worker.GROUP}.missing-key.{uuid.uuid4().hex}'
    worker.REDIS.xgroup_create(stream,group,id='0',mkstream=True)
    worker.REDIS.xadd(stream,{'tenant_id':tenant,'task_id':task,'execution_id':execution})
    worker.REDIS.xreadgroup(group,'misconfigured-worker',{stream:'>'},count=1)
    monkeypatch.setattr(worker,'STREAM',stream)
    monkeypatch.setattr(worker,'GROUP',group)
    monkeypatch.setattr(worker,'CONSUMER','replacement-worker')
    monkeypatch.setattr(worker,'CLAIM_IDLE_MS',0)
    monkeypatch.setattr(worker,'CLAIM_COUNT',5)
    monkeypatch.delenv('TASK_CONTEXT_PUBLIC_KEYS_JSON')
    try:
        assert worker.recover_pending_once()==0
        assert worker.REDIS.xpending(stream,group)['pending']==1
    finally:
        worker.REDIS.delete(stream)
