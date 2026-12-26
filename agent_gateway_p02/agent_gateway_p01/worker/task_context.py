"""Verification of short-lived, gateway-signed task authorization contexts."""
import json
import os

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


class InvalidTaskContext(ValueError):
    pass


class TaskContextConfigurationError(RuntimeError):
    pass


class ExpiredTaskContext(RuntimeError):
    pass


REQUIRED_CLAIMS = [
    'v',
    'iss',
    'aud',
    'sub',
    'agent_id',
    'tenant_id',
    'task_id',
    'execution_id',
    'jti',
    'iat',
    'nbf',
    'exp',
    'permissions',
    'allowed_tools',
    'policy_version',
]


def verify_task_context(token, tenant_id, task_id, execution_id):
    if not isinstance(token, str) or not token:
        raise InvalidTaskContext('Missing signed task context')

    issuer = os.getenv('TASK_CONTEXT_ISSUER')
    audience = os.getenv('TASK_CONTEXT_AUDIENCE')
    key_map = os.getenv('TASK_CONTEXT_PUBLIC_KEYS_JSON')
    if not issuer or not audience or not key_map:
        raise TaskContextConfigurationError('Task context verification is not configured')

    try:
        public_keys = json.loads(key_map)
    except json.JSONDecodeError:
        raise TaskContextConfigurationError('Task context public key configuration is invalid') from None
    if not isinstance(public_keys, dict) or not public_keys:
        raise TaskContextConfigurationError('No task context verification keys configured')

    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise InvalidTaskContext('Malformed signed task context') from None
    if header.get('alg') != 'EdDSA':
        raise InvalidTaskContext('Unsupported task context algorithm')
    if header.get('typ') != 'AGW-Task+JWT':
        raise InvalidTaskContext('Invalid task context type')
    key_id = header.get('kid')
    if not isinstance(key_id, str) or not key_id:
        raise InvalidTaskContext('Missing task context key id')
    public_key_pem = public_keys.get(key_id)
    if not isinstance(public_key_pem, str):
        raise InvalidTaskContext('Unknown task context key id')

    try:
        public_key = serialization.load_pem_public_key(public_key_pem.encode())
        if not isinstance(public_key, Ed25519PublicKey):
            raise TaskContextConfigurationError('Task context key must be Ed25519')
    except (ValueError, TypeError):
        raise TaskContextConfigurationError('Task context public key configuration is invalid') from None

    try:
        claims = jwt.decode(
            token,
            public_key,
            algorithms=['EdDSA'],
            issuer=issuer,
            audience=audience,
            options={'require': REQUIRED_CLAIMS},
        )
    except jwt.ExpiredSignatureError:
        raise ExpiredTaskContext('Signed task context expired; keep execution pending for reissue') from None
    except InvalidTaskContext:
        raise
    except (jwt.PyJWTError, TypeError, ValueError):
        raise InvalidTaskContext('Invalid signed task context') from None

    if claims.get('v') != '1.0':
        raise InvalidTaskContext('Unsupported task context version')
    if claims.get('iss') != issuer or claims.get('aud') != audience:
        raise InvalidTaskContext('Task context issuer or audience mismatch')

    bound_ids = {
        'tenant_id': tenant_id,
        'task_id': task_id,
        'execution_id': execution_id,
    }
    if any(str(claims.get(name)) != value for name, value in bound_ids.items()):
        raise InvalidTaskContext('Task context identity mismatch')

    for name in ('sub', 'agent_id', 'jti', 'policy_version'):
        if not isinstance(claims.get(name), str) or not claims[name].strip():
            raise InvalidTaskContext('Invalid task context claim')

    for name in ('permissions', 'allowed_tools'):
        value = claims.get(name)
        if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
            raise InvalidTaskContext('Invalid task context authorization claims')

    issued_at = claims['iat']
    expires_at = claims['exp']
    if not all(isinstance(value, int) for value in (issued_at, claims.get('nbf'), expires_at)):
        raise InvalidTaskContext('Invalid task context lifetime')
    try:
        max_lifetime = int(os.getenv('TASK_CONTEXT_MAX_LIFETIME_SECONDS', '900'))
    except ValueError:
        raise TaskContextConfigurationError('Task context maximum lifetime is invalid') from None
    if max_lifetime <= 0:
        raise TaskContextConfigurationError('Task context maximum lifetime must be positive')
    if expires_at <= issued_at or expires_at - issued_at > max_lifetime:
        raise InvalidTaskContext('Task context lifetime exceeds policy')

    return claims