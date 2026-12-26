import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from context_helper import TEST_KEY_ID, TEST_PRIVATE_KEY, create_context
from worker.task_context import ExpiredTaskContext, InvalidTaskContext, TaskContextConfigurationError, verify_task_context


def ids():
    return [str(uuid.uuid4()) for _ in range(3)]


def test_valid_signed_context_is_accepted():
    tenant, task, execution = ids()
    token = create_context(tenant, task, execution)

    claims = verify_task_context(token, tenant, task, execution)

    assert claims['allowed_tools'] == ['system.noop']
    assert claims['jti']


@pytest.mark.parametrize('changed_claim', ['tenant_id', 'task_id', 'execution_id'])
def test_context_bound_to_envelope_identity(changed_claim):
    tenant, task, execution = ids()
    token = create_context(tenant, task, execution)
    expected = {'tenant_id': tenant, 'task_id': task, 'execution_id': execution}
    expected[changed_claim] = str(uuid.uuid4())

    with pytest.raises(InvalidTaskContext):
        verify_task_context(token, expected['tenant_id'], expected['task_id'], expected['execution_id'])


def test_expired_context_is_rejected():
    tenant, task, execution = ids()
    token = create_context(tenant, task, execution, now=1)

    with pytest.raises(ExpiredTaskContext):
        verify_task_context(token, tenant, task, execution)


@pytest.mark.parametrize('claim', ['issuer', 'audience'])
def test_wrong_issuer_or_audience_is_rejected(claim):
    tenant, task, execution = ids()
    overrides = {'issuer': 'untrusted-issuer', 'audience': 'other-service'}
    token = create_context(tenant, task, execution, **{claim: overrides[claim]})

    with pytest.raises(InvalidTaskContext):
        verify_task_context(token, tenant, task, execution)


def test_future_issued_context_is_rejected():
    import time

    tenant, task, execution = ids()
    token = create_context(tenant, task, execution, now=int(time.time()) + 60)

    with pytest.raises(InvalidTaskContext):
        verify_task_context(token, tenant, task, execution)


def test_unknown_key_id_is_rejected():
    tenant, task, execution = ids()
    token = create_context(tenant, task, execution, kid='unknown-key')

    with pytest.raises(InvalidTaskContext, match='Unknown task context key id'):
        verify_task_context(token, tenant, task, execution)


def test_wrong_signature_is_rejected():
    tenant, task, execution = ids()
    token = create_context(tenant, task, execution)
    claims = jwt.decode(token, options={'verify_signature': False})
    other_key = Ed25519PrivateKey.generate()
    tampered = jwt.encode(claims, other_key, algorithm='EdDSA', headers={'kid': TEST_KEY_ID})

    with pytest.raises(InvalidTaskContext):
        verify_task_context(tampered, tenant, task, execution)


def test_non_eddsa_algorithm_is_rejected():
    tenant, task, execution = ids()
    claims = jwt.decode(create_context(tenant, task, execution), options={'verify_signature': False})
    token = jwt.encode(claims, 'test-only-not-a-signing-key-with-at-least-32-bytes', algorithm='HS256', headers={'kid': TEST_KEY_ID})

    with pytest.raises(InvalidTaskContext, match='Unsupported task context algorithm'):
        verify_task_context(token, tenant, task, execution)


def test_missing_public_key_configuration_is_operational_error(monkeypatch):
    tenant, task, execution = ids()
    token = create_context(tenant, task, execution)
    monkeypatch.delenv('TASK_CONTEXT_PUBLIC_KEYS_JSON')

    with pytest.raises(TaskContextConfigurationError):
        verify_task_context(token, tenant, task, execution)