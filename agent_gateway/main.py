import os
import uuid
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
import psycopg

from .auth import verify_bearer_token
from .models import CreateTaskRequest, Identity, ToolExecutionRequest
from .policy import PolicyEngine, PolicyRequest, PolicyDecision
from .postgres_store import PostgresGatewayStore, StoreConflict, StoreNotFound, ToolPolicyDenied
from .redis_stream import RedisTaskStream
from .store import GatewayStore


def create_app() -> FastAPI:
    app = FastAPI(
        title="Agent Gateway",
        version="0.1.0-p0",
        description="Minimal security and observability foundation for controlled AI agents.",
    )
    database_url = os.getenv("GATEWAY_DATABASE_URL")
    app.state.store = (
        PostgresGatewayStore(
            database_url,
            int(os.getenv("AGENT_MAX_TOOL_CALLS", "50")),
            float(os.getenv("AGENT_MAX_BUDGET_USD", "2.0")),
        )
        if database_url
        else GatewayStore()
    )
    app.state.policy = PolicyEngine(default_allow=False)
    app.state.task_stream = RedisTaskStream()
    app.state.max_tool_calls = int(os.getenv("AGENT_MAX_TOOL_CALLS", "50"))
    app.state.max_budget_usd = float(os.getenv("AGENT_MAX_BUDGET_USD", "2.0"))

    @app.middleware("http")
    async def trace_context(request: Request, call_next):
        trace_id = request.headers.get("traceparent", "").split("-", 2)[1] if (
            request.headers.get("traceparent", "").startswith("00-")
            and len(request.headers["traceparent"].split("-")) >= 3
        ) else uuid.uuid4().hex
        request.state.trace_id = trace_id
        response = await call_next(request)
        response.headers["x-trace-id"] = trace_id
        return response

    @app.get("/health/live")
    async def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        if not os.getenv("JWT_SECRET"):
            return JSONResponse(status_code=503, content={"status": "not-ready"})
        if os.getenv("GATEWAY_REQUIRE_PERSISTENCE") == "1" and not isinstance(app.state.store, PostgresGatewayStore):
            return JSONResponse(status_code=503, content={"status": "not-ready"})
        if isinstance(app.state.store, PostgresGatewayStore) and not app.state.store.ready():
            return JSONResponse(status_code=503, content={"status": "not-ready"})
        return {"status": "ready"}

    @app.post("/tasks", status_code=201)
    def create_task(
        body: CreateTaskRequest,
        identity: Annotated[Identity, Depends(verify_bearer_token)],
        request: Request,
    ):
        if identity.agent_id != body.agent_id:
            raise HTTPException(status_code=403, detail="Agent identity mismatch")
        try:
            if isinstance(app.state.store, PostgresGatewayStore):
                task = app.state.store.create_task(
                    identity.tenant_id,
                    body.agent_id,
                    body.name,
                    body.idempotency_key,
                    identity.subject,
                )
            else:
                task = app.state.store.create_task(
                    identity.tenant_id,
                    body.agent_id,
                    body.name,
                    body.idempotency_key,
                )
                app.state.task_stream.publish_task(task, request.state.trace_id)
        except StoreNotFound:
            raise HTTPException(status_code=404, detail="Agent not found")
        except StoreConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError:
            raise HTTPException(status_code=401, detail="Invalid tenant or agent identity")
        except psycopg.Error:
            raise HTTPException(status_code=503, detail="Task store unavailable")
        return task

    @app.get("/tasks/{task_id}")
    def get_task(
        task_id: str,
        identity: Annotated[Identity, Depends(verify_bearer_token)],
    ):
        task = app.state.store.get_task(identity.tenant_id, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return task

    @app.post("/tasks/{task_id}/cancel")
    def cancel_task(
        task_id: str,
        identity: Annotated[Identity, Depends(verify_bearer_token)],
    ):
        task = app.state.store.cancel_task(
            identity.tenant_id,
            task_id,
            identity.subject,
            "gateway.admin" in identity.roles,
        )
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return task

    @app.post("/admin/tasks/{task_id}/cancel")
    def admin_cancel_task(
        task_id: str,
        identity: Annotated[Identity, Depends(verify_bearer_token)],
    ):
        if "gateway.admin" not in identity.roles:
            raise HTTPException(status_code=403, detail="Admin role required")
        tenant_id = identity.tenant_id
        task = app.state.store.cancel_task(
            tenant_id,
            task_id,
            identity.subject,
            admin=True,
        )
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return task

    @app.post("/tasks/{task_id}/tools/execute")
    def execute_tool(
        task_id: str,
        body: ToolExecutionRequest,
        identity: Annotated[Identity, Depends(verify_bearer_token)],
        request: Request,
    ):
        task = app.state.store.get_task(identity.tenant_id, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        if identity.agent_id != task["agent_id"]:
            raise HTTPException(status_code=403, detail="Agent identity mismatch")

        policy_request = PolicyRequest(
            tenant_id=identity.tenant_id,
            agent_id=task["agent_id"],
            tool=body.tool,
            action=body.action,
        )
        try:
            decision, reason = app.state.policy.decide(policy_request, identity.permissions)
        except Exception:
            decision, reason = PolicyDecision.DENY, "policy-engine-error"
        app.state.store.audit_event(
            "policy.allowed" if decision == PolicyDecision.ALLOW else "policy.denied",
            identity.tenant_id,
            task["agent_id"],
            task_id,
            {
                "tool": body.tool,
                "action": body.action,
                "decision": decision.value,
                "reason": reason,
                "trace_id": request.state.trace_id,
                "actor": identity.subject,
            },
        )
        if decision != PolicyDecision.ALLOW:
            raise HTTPException(
                status_code=403,
                detail={"decision": "DENY", "reason": reason},
            )

        if isinstance(app.state.store, PostgresGatewayStore):
            try:
                execution = app.state.store.queue_tool_execution(
                    tenant_id=identity.tenant_id,
                    agent_id=task["agent_id"],
                    subject=identity.subject,
                    permissions=identity.permissions,
                    task_id=task_id,
                    tool=body.tool,
                    action=body.action,
                    arguments=body.arguments,
                    cost_usd=body.cost_usd,
                    idempotency_key=body.idempotency_key,
                    trace_id=request.state.trace_id,
                )
            except ToolPolicyDenied as exc:
                app.state.store.audit_event(
                    "policy.denied", identity.tenant_id, identity.agent_id, task_id,
                    {"tool": body.tool, "reason": str(exc), "actor": identity.subject},
                )
                raise HTTPException(status_code=403, detail={"decision": "DENY", "reason": str(exc)})
            except StoreConflict as exc:
                raise HTTPException(status_code=409, detail={"decision": "BLOCK", "reason": str(exc)})
            except StoreNotFound:
                raise HTTPException(status_code=404, detail="Task not found")
            except ValueError:
                raise HTTPException(status_code=404, detail="Task not found")
            except RuntimeError:
                raise HTTPException(status_code=503, detail="Task context signer unavailable")
            except psycopg.Error:
                raise HTTPException(status_code=503, detail="Task store unavailable")
            return {"task": task, "execution": "ACCEPTED", "execution_id": execution["execution_id"]}

        updated, limit_reason = app.state.store.execute_tool(
            identity.tenant_id,
            task["agent_id"],
            task_id,
            body.tool,
            body.action,
            cost_usd=body.cost_usd,
            max_tool_calls=app.state.max_tool_calls,
            max_budget_usd=app.state.max_budget_usd,
            idempotency_key=body.idempotency_key,
        )
        if limit_reason not in {"executed", "executed-idempotently"}:
            app.state.store.audit_event(
                "task.limit_blocked",
                identity.tenant_id,
                task["agent_id"],
                task_id,
                {
                    "tool": body.tool,
                    "reason": limit_reason,
                    "trace_id": request.state.trace_id,
                    "actor": identity.subject,
                },
            )
            raise HTTPException(
                status_code=409,
                detail={"decision": "BLOCK", "reason": limit_reason},
            )

        app.state.store.audit_event(
            "tool.executed",
            identity.tenant_id,
            task["agent_id"],
            task_id,
            {
                "tool": body.tool,
                "action": body.action,
                "trace_id": request.state.trace_id,
                "actor": identity.subject,
            },
        )
        return {"task": updated, "execution": "ACCEPTED"}

    @app.get("/tasks/{task_id}/executions/{execution_id}")
    def get_execution(
        task_id: str,
        execution_id: str,
        identity: Annotated[Identity, Depends(verify_bearer_token)],
    ):
        if not isinstance(app.state.store, PostgresGatewayStore):
            raise HTTPException(status_code=404, detail="Execution not found")
        try:
            execution = app.state.store.get_execution(identity.tenant_id, task_id, execution_id)
        except ValueError:
            raise HTTPException(status_code=404, detail="Execution not found")
        except psycopg.Error:
            raise HTTPException(status_code=503, detail="Execution store unavailable")
        if execution is None or execution["agent_id"] != identity.agent_id:
            raise HTTPException(status_code=404, detail="Execution not found")
        execution.pop("agent_id")
        return execution

    @app.get("/audit")
    def audit(
        identity: Annotated[Identity, Depends(verify_bearer_token)],
    ):
        if "gateway.audit.read" not in identity.permissions:
            raise HTTPException(status_code=403, detail="Audit read permission required")
        if isinstance(app.state.store, PostgresGatewayStore):
            events = app.state.store.list_audit(identity.tenant_id)
        else:
            events = [
                event
                for event in app.state.store.audit
                if event["tenant_id"] == identity.tenant_id
            ]
        return {"events": events}

    return app


app = create_app()
