from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"
    TIMED_OUT = "TIMED_OUT"


class CreateTaskRequest(BaseModel):
    agent_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=256)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class ToolExecutionRequest(BaseModel):
    tool: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=128)
    arguments: dict = Field(default_factory=dict)
    cost_usd: float = Field(default=0.0, ge=0.0, le=2.0)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class Identity(BaseModel):
    subject: str
    tenant_id: str
    agent_id: str
    permissions: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
