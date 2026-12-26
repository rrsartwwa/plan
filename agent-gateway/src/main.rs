use std::{
    collections::HashMap,
    sync::{Arc, Mutex},
};

use axum::{
    Json, Router,
    extract::{Path, State},
    http::{HeaderMap, StatusCode},
    routing::{get, post},
};
use jsonwebtoken::{Algorithm, DecodingKey, Validation, decode};
use serde::{Deserialize, Serialize};
use tracing_subscriber::{EnvFilter, fmt};

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
enum TaskStatus {
    Queued,
    Running,
    Succeeded,
    Failed,
    CancelRequested,
    Cancelled,
    TimedOut,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct Task {
    task_id: uuid::Uuid,
    tenant_id: String,
    agent_id: String,
    name: String,
    status: TaskStatus,
    tool_calls: u32,
    budget_usd: f64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct Claims {
    sub: String,
    tenant_id: String,
    agent_id: String,
    permissions: Vec<String>,
    roles: Vec<String>,
    iss: String,
    aud: String,
    exp: u64,
    iat: u64,
}

#[derive(Debug, Clone)]
struct Identity {
    subject: String,
    tenant_id: String,
    agent_id: String,
    permissions: Vec<String>,
    roles: Vec<String>,
}

#[derive(Debug, Deserialize)]
struct CreateTaskRequest {
    agent_id: String,
    name: String,
}

#[derive(Debug, Deserialize)]
struct ToolExecutionRequest {
    tool: String,
    action: String,
    #[serde(default)]
    cost_usd: f64,
    idempotency_key: Option<String>,
}

#[derive(Default)]
struct GatewayData {
    tasks: HashMap<uuid::Uuid, Task>,
    audit: Vec<AuditEvent>,
}

#[derive(Clone, Debug, Serialize)]
struct AuditEvent {
    event_type: String,
    tenant_id: String,
    agent_id: String,
    task_id: uuid::Uuid,
    decision: Option<String>,
    reason: Option<String>,
}

struct AppState {
    data: Mutex<GatewayData>,
    jwt_secret: String,
    jwt_issuer: String,
    jwt_audience: String,
    max_tool_calls: u32,
    max_budget_usd: f64,
}

#[derive(Debug)]
struct ApiError {
    status: StatusCode,
    message: String,
}

impl ApiError {
    fn unauthorized(message: impl Into<String>) -> Self {
        Self {
            status: StatusCode::UNAUTHORIZED,
            message: message.into(),
        }
    }

    fn forbidden(message: impl Into<String>) -> Self {
        Self {
            status: StatusCode::FORBIDDEN,
            message: message.into(),
        }
    }

    fn not_found(message: impl Into<String>) -> Self {
        Self {
            status: StatusCode::NOT_FOUND,
            message: message.into(),
        }
    }

    fn conflict(message: impl Into<String>) -> Self {
        Self {
            status: StatusCode::CONFLICT,
            message: message.into(),
        }
    }
}

fn error_response(error: ApiError) -> (StatusCode, Json<serde_json::Value>) {
    (
        error.status,
        Json(serde_json::json!({"detail": error.message})),
    )
}

fn bearer_token(headers: &HeaderMap) -> Result<&str, ApiError> {
    let value = headers
        .get(axum::http::header::AUTHORIZATION)
        .and_then(|header| header.to_str().ok())
        .ok_or_else(|| ApiError::unauthorized("Missing bearer token"))?;
    value
        .strip_prefix("Bearer ")
        .ok_or_else(|| ApiError::unauthorized("Invalid bearer token"))
}

fn authenticate(state: &AppState, headers: &HeaderMap) -> Result<Identity, ApiError> {
    let token = bearer_token(headers)?;
    let mut validation = Validation::new(Algorithm::HS256);
    validation.set_issuer(&[state.jwt_issuer.as_str()]);
    validation.set_audience(&[state.jwt_audience.as_str()]);

    let claims = decode::<Claims>(
        token,
        &DecodingKey::from_secret(state.jwt_secret.as_bytes()),
        &validation,
    )
    .map_err(|_| ApiError::unauthorized("Invalid or expired token"))?
    .claims;

    if claims.tenant_id.trim().is_empty() || claims.agent_id.trim().is_empty() {
        return Err(ApiError::unauthorized("Invalid tenant or agent identity"));
    }

    Ok(Identity {
        subject: claims.sub,
        tenant_id: claims.tenant_id,
        agent_id: claims.agent_id,
        permissions: claims.permissions,
        roles: claims.roles,
    })
}

enum PolicyDecision {
    Allow,
    Deny,
}

fn enforce_policy(identity: &Identity, tool: &str) -> (PolicyDecision, &'static str) {
    const DENIED_TOOLS: [&str; 3] = ["kubernetes.delete", "secrets.read", "production.deploy"];

    if DENIED_TOOLS.contains(&tool) {
        return (PolicyDecision::Deny, "denied-tool");
    }

    if !identity
        .permissions
        .iter()
        .any(|permission| permission == &format!("tool:{tool}"))
    {
        return (PolicyDecision::Deny, "missing-tool-permission");
    }

    if matches!(tool, "repository.read" | "repository.create_pr") {
        (PolicyDecision::Allow, "allowlisted-tool")
    } else {
        (PolicyDecision::Deny, "tool-not-allowlisted")
    }
}

async fn live() -> Json<serde_json::Value> {
    Json(serde_json::json!({"status": "ok"}))
}

async fn ready(State(state): State<Arc<AppState>>) -> (StatusCode, Json<serde_json::Value>) {
    if state.jwt_secret.is_empty() {
        (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(serde_json::json!({"status": "not-ready"})),
        )
    } else {
        (StatusCode::OK, Json(serde_json::json!({"status": "ready"})))
    }
}

async fn create_task(
    State(state): State<Arc<AppState>>,
    headers: HeaderMap,
    Json(request): Json<CreateTaskRequest>,
) -> Result<(StatusCode, Json<Task>), (StatusCode, Json<serde_json::Value>)> {
    let identity = authenticate(&state, &headers).map_err(error_response)?;
    if identity.agent_id != request.agent_id {
        return Err(error_response(ApiError::forbidden(
            "Agent identity mismatch",
        )));
    }

    let task = Task {
        task_id: uuid::Uuid::new_v4(),
        tenant_id: identity.tenant_id.clone(),
        agent_id: identity.agent_id,
        name: request.name,
        status: TaskStatus::Queued,
        tool_calls: 0,
        budget_usd: 0.0,
    };

    let mut data = state
        .data
        .lock()
        .map_err(|_| error_response(ApiError::conflict("Gateway state unavailable")))?;
    data.tasks.insert(task.task_id, task.clone());
    data.audit.push(AuditEvent {
        event_type: "task.created".to_string(),
        tenant_id: task.tenant_id.clone(),
        agent_id: task.agent_id.clone(),
        task_id: task.task_id,
        decision: None,
        reason: None,
    });

    Ok((StatusCode::CREATED, Json(task)))
}

async fn get_task(
    State(state): State<Arc<AppState>>,
    headers: HeaderMap,
    Path(task_id): Path<uuid::Uuid>,
) -> Result<Json<Task>, (StatusCode, Json<serde_json::Value>)> {
    let identity = authenticate(&state, &headers).map_err(error_response)?;
    let data = state
        .data
        .lock()
        .map_err(|_| error_response(ApiError::conflict("Gateway state unavailable")))?;
    let task = data
        .tasks
        .get(&task_id)
        .filter(|task| task.tenant_id == identity.tenant_id)
        .cloned()
        .ok_or_else(|| error_response(ApiError::not_found("Task not found")))?;
    Ok(Json(task))
}

async fn cancel_task(
    State(state): State<Arc<AppState>>,
    headers: HeaderMap,
    Path(task_id): Path<uuid::Uuid>,
) -> Result<Json<Task>, (StatusCode, Json<serde_json::Value>)> {
    let identity = authenticate(&state, &headers).map_err(error_response)?;
    let mut data = state
        .data
        .lock()
        .map_err(|_| error_response(ApiError::conflict("Gateway state unavailable")))?;
    let mut task = data
        .tasks
        .get(&task_id)
        .filter(|task| task.tenant_id == identity.tenant_id)
        .cloned()
        .ok_or_else(|| error_response(ApiError::not_found("Task not found")))?;
    task.status = TaskStatus::CancelRequested;
    data.tasks.insert(task_id, task.clone());
    let tenant_id = task.tenant_id.clone();
    let agent_id = task.agent_id.clone();
    let cancelled_task_id = task.task_id;
    let reason = identity.subject;
    data.audit.push(AuditEvent {
        event_type: "task.cancel_requested".to_string(),
        tenant_id,
        agent_id,
        task_id: cancelled_task_id,
        decision: Some("CANCEL_REQUESTED".to_string()),
        reason: Some(reason),
    });
    Ok(Json(task.clone()))
}

async fn execute_tool(
    State(state): State<Arc<AppState>>,
    headers: HeaderMap,
    Path(task_id): Path<uuid::Uuid>,
    Json(request): Json<ToolExecutionRequest>,
) -> Result<Json<serde_json::Value>, (StatusCode, Json<serde_json::Value>)> {
    let identity = authenticate(&state, &headers).map_err(error_response)?;
    let mut data = state
        .data
        .lock()
        .map_err(|_| error_response(ApiError::conflict("Gateway state unavailable")))?;
    let mut task = data
        .tasks
        .get(&task_id)
        .filter(|task| task.tenant_id == identity.tenant_id)
        .cloned()
        .ok_or_else(|| error_response(ApiError::not_found("Task not found")))?;

    if task.agent_id != identity.agent_id {
        return Err(error_response(ApiError::forbidden(
            "Agent identity mismatch",
        )));
    }

    let (decision, reason) = enforce_policy(&identity, &request.tool);
    let decision_name = match decision {
        PolicyDecision::Allow => "ALLOW",
        PolicyDecision::Deny => "DENY",
    };
    let tenant_id = task.tenant_id.clone();
    let agent_id = task.agent_id.clone();
    let audited_task_id = task.task_id;
    let audited_reason = reason.to_string();
    data.audit.push(AuditEvent {
        event_type: "policy.denied".to_string(),
        tenant_id,
        agent_id,
        task_id: audited_task_id,
        decision: Some(decision_name.to_string()),
        reason: Some(audited_reason),
    });

    if matches!(decision, PolicyDecision::Deny) {
        return Err(error_response(ApiError::forbidden(reason)));
    }
    if matches!(
        task.status,
        TaskStatus::CancelRequested | TaskStatus::Cancelled | TaskStatus::TimedOut
    ) {
        return Err(error_response(ApiError::conflict("Task cancelled")));
    }
    if task.tool_calls >= state.max_tool_calls {
        return Err(error_response(ApiError::conflict("Tool limit exceeded")));
    }
    if task.budget_usd + request.cost_usd > state.max_budget_usd {
        return Err(error_response(ApiError::conflict("Budget exceeded")));
    }

    task.tool_calls += 1;
    task.budget_usd = (task.budget_usd + request.cost_usd).round();
    task.status = TaskStatus::Running;
    data.tasks.insert(task_id, task.clone());

    Ok(Json(serde_json::json!({
        "task": task,
        "execution": "ACCEPTED"
    })))
}

fn parse_u32_env(name: &str, default: u32) -> u32 {
    std::env::var(name)
        .ok()
        .and_then(|value| value.parse().ok())
        .unwrap_or(default)
}

fn parse_f64_env(name: &str, default: f64) -> f64 {
    std::env::var(name)
        .ok()
        .and_then(|value| value.parse().ok())
        .unwrap_or(default)
}

#[tokio::main]
async fn main() {
    fmt()
        .with_env_filter(EnvFilter::from_default_env())
        .json()
        .init();

    let state = Arc::new(AppState {
        data: Mutex::new(GatewayData::default()),
        jwt_secret: std::env::var("JWT_SECRET").unwrap_or_default(),
        jwt_issuer: std::env::var("JWT_ISSUER").unwrap_or_default(),
        jwt_audience: std::env::var("JWT_AUDIENCE").unwrap_or_default(),
        max_tool_calls: parse_u32_env("AGENT_MAX_TOOL_CALLS", 50),
        max_budget_usd: parse_f64_env("AGENT_MAX_BUDGET_USD", 2.0),
    });

    let app = Router::new()
        .route("/health/live", get(live))
        .route("/health/ready", get(ready))
        .route("/tasks", post(create_task))
        .route("/tasks/{task_id}", get(get_task))
        .route("/tasks/{task_id}/cancel", post(cancel_task))
        .route("/tasks/{task_id}/tools/execute", post(execute_tool))
        .with_state(state);

    let listener = tokio::net::TcpListener::bind("0.0.0.0:8000")
        .await
        .expect("failed to bind TCP listener");
    tracing::info!("Agent Gateway listening on 0.0.0.0:8000");
    axum::serve(listener, app)
        .await
        .expect("Gateway server failed");
}

#[cfg(test)]
mod tests {
    use super::*;

    fn identity(permissions: Vec<&str>) -> Identity {
        Identity {
            subject: "user-123".to_string(),
            tenant_id: "tenant-a".to_string(),
            agent_id: "agent-123".to_string(),
            permissions: permissions.into_iter().map(str::to_string).collect(),
            roles: Vec::new(),
        }
    }

    #[test]
    fn denied_tool_is_rejected_by_default() {
        let (decision, reason) = enforce_policy(
            &identity(vec!["tool:kubernetes.delete"]),
            "kubernetes.delete",
        );
        assert!(matches!(decision, PolicyDecision::Deny));
        assert_eq!(reason, "denied-tool");
    }

    #[test]
    fn missing_permission_is_rejected() {
        let (decision, reason) = enforce_policy(&identity(Vec::new()), "repository.read");
        assert!(matches!(decision, PolicyDecision::Deny));
        assert_eq!(reason, "missing-tool-permission");
    }

    #[test]
    fn allowlisted_tool_requires_permission() {
        let (decision, reason) =
            enforce_policy(&identity(vec!["tool:repository.read"]), "repository.read");
        assert!(matches!(decision, PolicyDecision::Allow));
        assert_eq!(reason, "allowlisted-tool");
    }

    #[test]
    fn unknown_tool_is_rejected() {
        let (decision, reason) =
            enforce_policy(&identity(vec!["tool:unknown.tool"]), "unknown.tool");
        assert!(matches!(decision, PolicyDecision::Deny));
        assert_eq!(reason, "tool-not-allowlisted");
    }
}
