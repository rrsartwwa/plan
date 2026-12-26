"""Transactional PostgreSQL persistence for the FastAPI Gateway."""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from contextlib import contextmanager
from decimal import Decimal
from typing import Any, Iterator

import psycopg
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .context_signer import sign_task_context


class StoreNotFound(Exception):
    pass


class StoreConflict(Exception):
    pass


class ToolPolicyDenied(Exception):
    pass


class PostgresGatewayStore:
    def __init__(self, database_url: str, max_tool_calls: int, max_budget_usd: float):
        self.database_url = database_url
        self.max_tool_calls = max_tool_calls
        self.max_budget_usd = Decimal(str(max_budget_usd))

    @property
    def signer_configured(self) -> bool:
        if not all(os.getenv(name) for name in (
            "TASK_CONTEXT_PRIVATE_KEY_PEM",
            "TASK_CONTEXT_KEY_ID",
            "TASK_CONTEXT_ISSUER",
            "TASK_CONTEXT_AUDIENCE",
        )):
            return False
        pem = os.environ["TASK_CONTEXT_PRIVATE_KEY_PEM"].replace("\\n", "\n")
        try:
            key = serialization.load_pem_private_key(pem.encode(), password=None)
        except (TypeError, ValueError):
            return False
        return isinstance(key, Ed25519PrivateKey)

    def ready(self) -> bool:
        if not self.signer_configured:
            return False
        try:
            with psycopg.connect(self.database_url) as db:
                db.execute("SELECT 1 FROM tasks LIMIT 0")
        except psycopg.Error:
            return False
        return True

    @contextmanager
    def transaction(self, tenant_id: str) -> Iterator[psycopg.Connection]:
        tenant = str(uuid.UUID(str(tenant_id)))
        with psycopg.connect(self.database_url) as db:
            db.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            yield db

    @staticmethod
    def _task(row: tuple[Any, ...]) -> dict[str, Any]:
        task_id, tenant_id, agent_id, name, status, used, budget_spent, budget_limit, created_at, updated_at = row
        return {
            "task_id": str(task_id),
            "tenant_id": str(tenant_id),
            "agent_id": str(agent_id),
            "name": name,
            "status": status,
            "tool_calls": used,
            "budget_usd": float(budget_spent),
            "budget_limit_usd": float(budget_limit),
            "created_at": created_at,
            "updated_at": updated_at,
        }

    @staticmethod
    def _select_task(db: psycopg.Connection, tenant_id: str, task_id: str):
        return db.execute(
            """SELECT id,tenant_id,agent_id,name,status,used_tool_calls,budget_spent,
                      budget_limit,created_at,updated_at
               FROM tasks WHERE tenant_id=%s AND id=%s""",
            (tenant_id, task_id),
        ).fetchone()

    def create_task(
        self,
        tenant_id: str,
        agent_id: str,
        name: str,
        idempotency_key: str | None,
        actor_subject: str,
    ) -> dict[str, Any]:
        tenant = str(uuid.UUID(str(tenant_id)))
        agent = str(uuid.UUID(str(agent_id)))
        task_id = str(uuid.uuid4())
        with self.transaction(tenant) as db:
            if db.execute("SELECT 1 FROM agents WHERE tenant_id=%s AND id=%s", (tenant, agent)).fetchone() is None:
                raise StoreNotFound("Agent not found")
            inserted = db.execute(
                """INSERT INTO tasks
                   (id,tenant_id,agent_id,name,status,max_tool_calls,budget_limit,create_idempotency_key)
                   VALUES (%s,%s,%s,%s,'PENDING',%s,%s,%s)
                   ON CONFLICT (tenant_id,agent_id,create_idempotency_key)
                     WHERE create_idempotency_key IS NOT NULL DO NOTHING
                   RETURNING id""",
                (task_id, tenant, agent, name, self.max_tool_calls, self.max_budget_usd, idempotency_key),
            ).fetchone()
            if inserted is None:
                existing = db.execute(
                    """SELECT id,name FROM tasks
                       WHERE tenant_id=%s AND agent_id=%s AND create_idempotency_key=%s""",
                    (tenant, agent, idempotency_key),
                ).fetchone()
                if existing is None:
                    raise StoreConflict("Task idempotency conflict")
                if existing[1] != name:
                    raise StoreConflict("Idempotency key reused with different task data")
                task_id = str(existing[0])
            else:
                db.execute(
                    "INSERT INTO security_audit(tenant_id,task_id,action,metadata) VALUES (%s,%s,%s,%s)",
                    (tenant, task_id, "task.created", json.dumps({"actor": actor_subject})),
                )
            return self._task(self._select_task(db, tenant, task_id))

    def get_task(self, tenant_id: str, task_id: str) -> dict[str, Any] | None:
        try:
            tenant = str(uuid.UUID(str(tenant_id)))
            task = str(uuid.UUID(str(task_id)))
        except ValueError:
            return None
        with self.transaction(tenant) as db:
            row = self._select_task(db, tenant, task)
            return self._task(row) if row else None

    def cancel_task(self, tenant_id: str, task_id: str, actor_subject: str, admin: bool = False):
        try:
            task_id = str(uuid.UUID(str(task_id)))
            tenant = str(uuid.UUID(str(tenant_id)))
        except ValueError:
            return None
        with self.transaction(tenant) as db:
            db.execute(
                """UPDATE tasks SET status='CANCEL_REQUESTED',cancel_requested_at=now(),updated_at=now()
                   WHERE tenant_id=%s AND id=%s AND status NOT IN ('CANCELLED','SUCCEEDED','FAILED')""",
                (tenant, task_id),
            )
            row = self._select_task(db, tenant, task_id)
            if row is None:
                return None
            db.execute(
                "INSERT INTO security_audit(tenant_id,task_id,action,metadata) VALUES (%s,%s,%s,%s)",
                (tenant, task_id, "task.cancel_requested", json.dumps({"actor": actor_subject, "admin": admin})),
            )
            return self._task(row)

    def audit_event(self, event_type: str, tenant_id: str, agent_id: str, task_id: str, details: dict[str, Any]) -> None:
        tenant = str(uuid.UUID(str(tenant_id)))
        task = str(uuid.UUID(str(task_id)))
        with self.transaction(tenant) as db:
            db.execute(
                "INSERT INTO security_audit(tenant_id,task_id,action,metadata) VALUES (%s,%s,%s,%s)",
                (tenant, task, event_type, json.dumps({"agent_id": agent_id, **details})),
            )

    def list_audit(self, tenant_id: str) -> list[dict[str, Any]]:
        try:
            tenant = str(uuid.UUID(str(tenant_id)))
        except ValueError:
            return []
        with self.transaction(tenant) as db:
            rows = db.execute(
                "SELECT id,task_id,action,metadata,occurred_at FROM security_audit WHERE tenant_id=%s ORDER BY occurred_at",
                (tenant,),
            ).fetchall()
        return [
            {"event_id": str(event_id), "task_id": str(task_id) if task_id else None,
             "event_type": action, "details": metadata, "timestamp": occurred_at}
            for event_id, task_id, action, metadata, occurred_at in rows
        ]

    def queue_tool_execution(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        subject: str,
        permissions: list[str],
        task_id: str,
        tool: str,
        action: str,
        arguments: dict[str, Any],
        cost_usd: float,
        idempotency_key: str | None,
        trace_id: str,
    ) -> dict[str, Any]:
        try:
            tenant = str(uuid.UUID(str(tenant_id)))
            agent = str(uuid.UUID(str(agent_id)))
            task = str(uuid.UUID(str(task_id)))
        except ValueError:
            raise StoreNotFound("Invalid tenant, agent, or task identity") from None
        if "tools:execute" not in permissions or f"tool:{tool}" not in permissions:
            raise ToolPolicyDenied("Missing tool permission")

        request_payload = {"action": action, "arguments": arguments}
        canonical = json.dumps(
            {"tool": tool, "payload": request_payload, "cost_usd": str(cost_usd)},
            sort_keys=True,
            separators=(",", ":"),
        )
        request_hash = hashlib.sha256(canonical.encode()).hexdigest()
        key = idempotency_key or str(uuid.uuid4())
        cost = Decimal(str(cost_usd))

        with self.transaction(tenant) as db:
            task_row = db.execute(
                """SELECT agent_id,status,cancel_requested_at,budget_limit,budget_reserved,budget_spent
                   FROM tasks WHERE tenant_id=%s AND id=%s FOR UPDATE""",
                (tenant, task),
            ).fetchone()
            if task_row is None:
                raise StoreNotFound("Task not found")
            if str(task_row[0]) != agent:
                raise ToolPolicyDenied("Agent identity mismatch")
            if task_row[2] is not None or task_row[1] in ("CANCEL_REQUESTED", "CANCELLED", "SUCCEEDED", "FAILED"):
                raise StoreConflict("Task is not accepting executions")
            existing = db.execute(
                """SELECT id,request_hash,status FROM tool_executions
                   WHERE tenant_id=%s AND task_id=%s AND idempotency_key=%s""",
                (tenant, task, key),
            ).fetchone()
            if existing:
                if existing[1] != request_hash:
                    raise StoreConflict("Idempotency key reused with different execution data")
                return {"execution_id": str(existing[0]), "status": existing[2], "idempotent": True}

            policy = db.execute(
                "SELECT policy_version FROM tenant_tool_policies WHERE tenant_id=%s AND tool_name=%s AND enabled=true",
                (tenant, tool),
            ).fetchone()
            if policy is None:
                raise ToolPolicyDenied("Tool is not enabled for this tenant")
            if cost < 0 or cost > Decimal(task_row[3]) - Decimal(task_row[4]) - Decimal(task_row[5]):
                raise StoreConflict("Budget exceeded")
            if not self.signer_configured:
                raise RuntimeError("Gateway task context signer is not configured")
            policy_version = policy[0]
            execution_id = str(uuid.uuid4())
            private_key = os.getenv("TASK_CONTEXT_PRIVATE_KEY_PEM", "").replace("\\n", "\n")
            if not private_key:
                raise RuntimeError("Gateway task context signing key is not configured")
            signed_context = sign_task_context(
                private_key,
                os.environ["TASK_CONTEXT_KEY_ID"],
                os.environ["TASK_CONTEXT_ISSUER"],
                os.environ["TASK_CONTEXT_AUDIENCE"],
                subject=subject,
                agent_id=agent,
                tenant_id=tenant,
                task_id=task,
                execution_id=execution_id,
                permissions=permissions,
                allowed_tools=[tool],
                policy_version=policy_version,
            )
            db.execute(
                """INSERT INTO tool_executions
                   (id,tenant_id,task_id,tool_name,idempotency_key,request_hash,policy_version,
                    signed_task_context,request_payload,estimated_cost)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)""",
                (execution_id, tenant, task, tool, key, request_hash, policy_version,
                 signed_context, json.dumps(request_payload), cost),
            )
            db.execute(
                "INSERT INTO outbox_events(tenant_id,task_id,event_type,payload) VALUES (%s,%s,%s,%s::jsonb)",
                (tenant, task, "execution.ready", json.dumps({"execution_id": execution_id})),
            )
            db.execute(
                "INSERT INTO security_audit(tenant_id,task_id,action,metadata) VALUES (%s,%s,%s,%s::jsonb)",
                (tenant, task, "gateway.execution_admitted",
                 json.dumps({"tool": tool, "policy_version": policy_version, "trace_id": trace_id, "actor": subject})),
            )
            return {"execution_id": execution_id, "status": "PENDING", "idempotent": False}

    def get_execution(self, tenant_id: str, task_id: str, execution_id: str) -> dict[str, Any] | None:
        try:
            tenant = str(uuid.UUID(str(tenant_id)))
            task = str(uuid.UUID(str(task_id)))
            execution = str(uuid.UUID(str(execution_id)))
        except ValueError:
            return None
        with self.transaction(tenant) as db:
            row = db.execute(
                """SELECT e.id,e.tool_name,e.status,e.result,e.created_at,e.completed_at,t.agent_id
                   FROM tool_executions e JOIN tasks t ON t.tenant_id=e.tenant_id AND t.id=e.task_id
                   WHERE e.tenant_id=%s AND e.task_id=%s AND e.id=%s""",
                (tenant, task, execution),
            ).fetchone()
        if row is None:
            return None
        return {"execution_id": str(row[0]), "tool": row[1], "status": row[2], "result": row[3],
                "created_at": row[4], "completed_at": row[5], "agent_id": str(row[6])}
