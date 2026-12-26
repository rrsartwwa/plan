"""RLS integration suite with seeded two-tenant fixtures and fail-closed assertions."""
import os
import uuid
import pytest
import psycopg

RUNTIME = os.getenv('RLS_TEST_DSN')
ADMIN = os.getenv('RLS_ADMIN_DSN')
pytestmark = pytest.mark.skipif(not RUNTIME or not ADMIN, reason='Set RLS_TEST_DSN and RLS_ADMIN_DSN')

@pytest.fixture
def seeded():
    a, b = uuid.uuid4(), uuid.uuid4()
    agent_a, agent_b = uuid.uuid4(), uuid.uuid4()
    task_a, task_b = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(ADMIN) as admin:
        admin.execute('INSERT INTO tenants(id,name) VALUES (%s,%s),(%s,%s)',(a,'A',b,'B'))
        admin.execute('INSERT INTO agents(id,tenant_id,name) VALUES (%s,%s,%s),(%s,%s,%s)',(agent_a,a,'A',agent_b,b,'B'))
        admin.execute('INSERT INTO tasks(id,tenant_id,agent_id,max_tool_calls,budget_limit) VALUES (%s,%s,%s,2,10),(%s,%s,%s,2,10)',(task_a,a,agent_a,task_b,b,agent_b))
        admin.commit()  # visible to independent runtime connection
        try:
            yield a,b,task_a,task_b
        finally:
            admin.execute('DELETE FROM tasks WHERE tenant_id IN (%s,%s)',(a,b))
            admin.execute('DELETE FROM agents WHERE tenant_id IN (%s,%s)',(a,b))
            admin.execute('DELETE FROM tenants WHERE id IN (%s,%s)',(a,b))
            admin.commit()

@pytest.fixture
def runtime():
    with psycopg.connect(RUNTIME) as db:
        row = db.execute('SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()
        assert row == (False,False)
        assert not db.execute("SELECT pg_get_userbyid(relowner)=current_user FROM pg_class WHERE oid='tasks'::regclass").fetchone()[0]
        yield db
        db.rollback()

def set_tenant(db, tid):
    db.execute('SELECT set_config(%s,%s,true)',('app.tenant_id',str(tid)))

def test_cross_tenant_select(seeded,runtime):
    a,b,task_a,task_b=seeded
    set_tenant(runtime,a)
    assert runtime.execute('SELECT id FROM tasks WHERE id=%s',(task_a,)).fetchone()
    assert runtime.execute('SELECT id FROM tasks WHERE id=%s',(task_b,)).fetchone() is None
    set_tenant(runtime,b)
    assert runtime.execute('SELECT id FROM tasks WHERE id=%s',(task_a,)).fetchone() is None
    assert runtime.execute('SELECT id FROM tasks WHERE id=%s',(task_b,)).fetchone()

def test_cross_tenant_update_no_effect(seeded,runtime):
    a,b,_,task_b=seeded
    set_tenant(runtime,a)
    assert runtime.execute("UPDATE tasks SET status='CANCEL_REQUESTED' WHERE id=%s RETURNING id",(task_b,)).fetchone() is None

def test_cross_tenant_insert_denied(seeded,runtime):
    a,b,task_a,_=seeded
    set_tenant(runtime,a)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        runtime.execute('INSERT INTO outbox_events(tenant_id,task_id,event_type) VALUES (%s,%s,%s)',(b,task_a,'forbidden'))

def test_missing_context_denies_read(seeded,runtime):
    runtime.execute('RESET app.tenant_id')
    assert runtime.execute('SELECT count(*) FROM tasks').fetchone()[0]==0

def test_rls_enabled_for_all_tables(runtime):
    names=['agents','tasks','tool_executions','execution_attempts','budget_reservations','outbox_events','security_audit']
    rows=runtime.execute('SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class WHERE relname=ANY(%s)',(names,)).fetchall()
    assert len(rows)==len(names)
    assert all(enabled and forced for _,enabled,forced in rows)

def test_cross_tenant_delete_denied(seeded,runtime):
    a,b,_,task_b=seeded
    set_tenant(runtime,a)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        runtime.execute('DELETE FROM tasks WHERE id=%s',(task_b,))
