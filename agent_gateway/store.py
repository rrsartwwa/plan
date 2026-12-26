from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from .models import TaskStatus


class GatewayStore:
    def __init__(self):
        self._lock = threading.RLock()
        self.tasks: dict[str, dict[str, Any]] = {}
        self.audit: list[dict[str, Any]] = []
        self.idempotency: dict[tuple[str, str, str], str] = {}
        self.executed_tool_idempotency: dict[tuple[str, str, str], dict[str, Any]] = {}

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def create_task(
        self,
        tenant_id: str,
        agent_id: str,
        name: str,
        idempotency_key: str | None,
    ) -> dict[str, Any]:
        with self._lock:
            if idempotency_key:
                key = (tenant_id, agent_id, idempotency_key)
                existing_id = self.idempotency.get(key)
                if existing_id:
                    return self.tasks[existing_id]

            task_id = f"task-{len(self.tasks) + 1}"
            task = {
                "task_id": task_id,
                "tenant_id": tenant_id,
                "agent_id": agent_id,
                "name": name,
                "status": TaskStatus.QUEUED,
                "tool_calls": 0,
                "budget_usd": 0.0,
                "created_at": self.now(),
                "updated_at": self.now(),
            }
            self.tasks[task_id] = task
            if idempotency_key:
                self.idempotency[(tenant_id, agent_id, idempotency_key)] = task_id
            self.audit_event(
                "task.created",
                tenant_id,
                agent_id,
                task_id,
                {"status": TaskStatus.QUEUED.value},
            )
            return dict(task)

    def get_task(self, tenant_id: str, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            task = self.tasks.get(task_id)
            if not task or task["tenant_id"] != tenant_id:
                return None
            return dict(task)

    def cancel_task(
        self,
        tenant_id: str,
        task_id: str,
        actor_subject: str,
        admin: bool = False,
    ) -> dict[str, Any] | None:
        with self._lock:
            task = self.tasks.get(task_id)
            if not task or task["tenant_id"] != tenant_id:
                return None
            if task["status"] not in {
                TaskStatus.CANCEL_REQUESTED,
                TaskStatus.CANCELLED,
            }:
                task["status"] = TaskStatus.CANCEL_REQUESTED
                task["updated_at"] = self.now()
                task["cancel_requested_by"] = actor_subject
            self.audit_event(
                "task.cancel_requested",
                tenant_id,
                task["agent_id"],
                task_id,
                {
                    "actor": actor_subject,
                    "admin": admin,
                    "status": TaskStatus.CANCEL_REQUESTED.value,
                },
            )
            return dict(task)

    def audit_event(
        self,
        event_type: str,
        tenant_id: str,
        agent_id: str,
        task_id: str,
        details: dict[str, Any],
    ) -> None:
        self.audit.append(
            {
                "event_type": event_type,
                "tenant_id": tenant_id,
                "agent_id": agent_id,
                "task_id": task_id,
                "timestamp": self.now(),
                **details,
            }
        )

    def execute_tool(
        self,
        tenant_id: str,
        agent_id: str,
        task_id: str,
        tool: str,
        action: str,
        cost_usd: float,
        max_tool_calls: int,
        max_budget_usd: float,
        idempotency_key: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        with self._lock:
            task = self.tasks.get(task_id)
            if not task or task["tenant_id"] != tenant_id:
                return None, "task-not-found"
            if idempotency_key:
                key = (tenant_id, task_id, idempotency_key)
                completed = self.executed_tool_idempotency.get(key)
                if completed:
                    return completed, "executed-idempotently"
            if task["status"] in {
                TaskStatus.CANCEL_REQUESTED,
                TaskStatus.CANCELLED,
                TaskStatus.TIMED_OUT,
            }:
                return task, "cancelled"
            if task["tool_calls"] >= max_tool_calls:
                return task, "tool-limit-exceeded"
            if task["budget_usd"] + cost_usd > max_budget_usd:
                return task, "budget-exceeded"

            task["tool_calls"] += 1
            task["budget_usd"] = round(task["budget_usd"] + cost_usd, 6)
            task["status"] = TaskStatus.RUNNING
            task["updated_at"] = self.now()
            if idempotency_key:
                self.executed_tool_idempotency[(tenant_id, task_id, idempotency_key)] = dict(task)
            return dict(task), "executed"
