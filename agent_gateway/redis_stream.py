import os
from typing import Any

import redis


class RedisTaskStream:
    def __init__(self):
        url = os.getenv("REDIS_URL")
        self.stream = os.getenv("REDIS_TASK_STREAM", "agent-gateway.tasks")
        self._client = redis.Redis.from_url(url, decode_responses=True) if url else None

    def publish_task(self, task: dict[str, Any], trace_id: str) -> str | None:
        if self._client is None:
            return None
        return self._client.xadd(
            self.stream,
            {
                "task_id": task["task_id"],
                "tenant_id": task["tenant_id"],
                "agent_id": task["agent_id"],
                "trace_id": trace_id,
                "status": task["status"].value if hasattr(task["status"], "value") else str(task["status"]),
            },
        )
