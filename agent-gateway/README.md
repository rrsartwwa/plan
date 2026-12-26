# Agent Gateway - Rust/Axum

Minimalna implementacja P0 w Rust/Axum.

## Wymagania

- Rust stable
- Cargo

## Uruchomienie

```bash
export JWT_SECRET='replace-with-at-least-32-byte-random-secret'
export JWT_ISSUER='agent-gateway'
export JWT_AUDIENCE='agent-gateway-api'
export AGENT_MAX_TOOL_CALLS='50'
export AGENT_MAX_BUDGET_USD='2.0'

cargo run --manifest-path agent-gateway/Cargo.toml
```

## Testy

```bash
cargo test --manifest-path agent-gateway/Cargo.toml
```

## API P0

- `GET /health/live`
- `GET /health/ready`
- `POST /tasks`
- `GET /tasks/{task_id}`
- `POST /tasks/{task_id}/cancel`
- `POST /tasks/{task_id}/tools/execute`

Wszystkie endpointy oprócz health wymagają bearer token z poprawnym issuer,
audience, podpisem i `tenant_id`/`agent_id`. Tool execution stosuje
default-deny i egzekwuje limit wywołań oraz budżetu.
