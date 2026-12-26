import json
import os
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from agent_gateway.context_signer import sign_task_context


TEST_KEY_ID = 'integration-test-ed25519'
TEST_PRIVATE_KEY = Ed25519PrivateKey.generate()
TEST_PRIVATE_KEY_PEM = TEST_PRIVATE_KEY.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption(),
).decode()
TEST_PUBLIC_KEY = TEST_PRIVATE_KEY.public_key().public_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PublicFormat.SubjectPublicKeyInfo,
).decode()
os.environ['TASK_CONTEXT_ISSUER'] = 'agent-gateway-test'
os.environ['TASK_CONTEXT_AUDIENCE'] = 'agent-worker-test'
os.environ['TASK_CONTEXT_PUBLIC_KEYS_JSON'] = json.dumps({TEST_KEY_ID: TEST_PUBLIC_KEY})
os.environ['TASK_CONTEXT_PRIVATE_KEY_PEM'] = TEST_PRIVATE_KEY_PEM
os.environ['TASK_CONTEXT_KEY_ID'] = TEST_KEY_ID


def create_context(tenant_id, task_id, execution_id, *, agent_id=None, tool='system.noop', lifetime=300,
                   kid=TEST_KEY_ID, issuer=None, audience=None, now=None):
    return sign_task_context(
        TEST_PRIVATE_KEY_PEM,
        kid,
        issuer or os.environ['TASK_CONTEXT_ISSUER'],
        audience or os.environ['TASK_CONTEXT_AUDIENCE'],
        subject='test-user',
        agent_id=agent_id or uuid.uuid4(),
        tenant_id=tenant_id,
        task_id=task_id,
        execution_id=execution_id,
        permissions=['tools:execute', f'tool:{tool}'],
        allowed_tools=[tool],
        policy_version='p0',
        lifetime_seconds=lifetime,
        now=now,
    )