"""Gateway issuer for short-lived task authorization contexts."""
import time
import uuid

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def sign_task_context(
    private_key_pem: str,
    key_id: str,
    issuer: str,
    audience: str,
    *,
    subject: str,
    agent_id: str,
    tenant_id: str,
    task_id: str,
    execution_id: str,
    permissions: list[str],
    allowed_tools: list[str],
    policy_version: str,
    lifetime_seconds: int = 300,
    now: int | None = None,
) -> str:
    agent_id = str(uuid.UUID(str(agent_id)))
    if not all(isinstance(value, str) and value.strip() for value in (
        key_id, issuer, audience, subject, agent_id, policy_version
    )):
        raise ValueError("Task context identity fields are required")
    if not 0 < lifetime_seconds <= 900:
        raise ValueError("Task context lifetime must be between 1 and 900 seconds")
    if not all(isinstance(items, list) and all(isinstance(item, str) and item for item in items)
               for items in (permissions, allowed_tools)):
        raise ValueError("Task context permissions and tools must be string lists")

    issued_at = int(time.time()) if now is None else int(now)
    claims = {
        "v": "1.0",
        "iss": issuer,
        "aud": audience,
        "sub": subject,
        "agent_id": str(uuid.UUID(str(agent_id))),
        "tenant_id": str(uuid.UUID(str(tenant_id))),
        "task_id": str(uuid.UUID(str(task_id))),
        "execution_id": str(uuid.UUID(str(execution_id))),
        "jti": str(uuid.uuid4()),
        "iat": issued_at,
        "nbf": issued_at,
        "exp": issued_at + lifetime_seconds,
        "permissions": permissions,
        "allowed_tools": allowed_tools,
        "policy_version": policy_version,
    }
    return jwt.encode(
        claims,
        private_key_pem,
        algorithm="EdDSA",
        headers={"kid": key_id, "typ": "AGW-Task+JWT"},
    )
