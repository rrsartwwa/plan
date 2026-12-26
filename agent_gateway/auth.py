import os
from typing import Any

import jwt
from fastapi import Header, HTTPException

from .models import Identity


def verify_bearer_token(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Identity:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")

    token = authorization.removeprefix("Bearer ").strip()
    secret = os.getenv("JWT_SECRET")
    issuer = os.getenv("JWT_ISSUER")
    audience = os.getenv("JWT_AUDIENCE")
    if not secret:
        raise HTTPException(status_code=503, detail="Authentication is not configured")

    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            issuer=issuer,
            audience=audience,
            options={
                "require": ["sub", "tenant_id", "exp", "iat"],
                "verify_signature": True,
                "verify_exp": True,
                "verify_iat": True,
                "verify_iss": bool(issuer),
                "verify_aud": bool(audience),
            },
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidIssuerError:
        raise HTTPException(status_code=401, detail="Invalid token issuer")
    except jwt.InvalidAudienceError:
        raise HTTPException(status_code=401, detail="Invalid token audience")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

    tenant_id = claims["tenant_id"]
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise HTTPException(status_code=401, detail="Invalid tenant identity")

    permissions = claims.get("permissions", [])
    roles = claims.get("roles", [])
    if not isinstance(permissions, list) or not all(isinstance(v, str) for v in permissions):
        raise HTTPException(status_code=401, detail="Invalid permissions")
    if not isinstance(roles, list) or not all(isinstance(v, str) for v in roles):
        raise HTTPException(status_code=401, detail="Invalid roles")

    agent_id = claims.get("agent_id")
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise HTTPException(status_code=401, detail="Invalid agent identity")

    return Identity(
        subject=str(claims["sub"]),
        tenant_id=tenant_id,
        agent_id=agent_id,
        permissions=permissions,
        roles=roles,
    )
