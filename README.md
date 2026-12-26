# Agent Gateway P0

Minimalna implementacja foundational security dla wykonywania zadań przez
agentów AI.

## Uruchomienie

```bash
python3 -m pip install -r requirements.txt
export JWT_SECRET='replace-with-at-least-32-byte-random-secret'
export JWT_ISSUER='agent-gateway'
export JWT_AUDIENCE='agent-gateway-api'
python3 -m uvicorn agent_gateway.main:app --host 0.0.0.0 --port 8000
```

Opcjonalnie włącz publikację zadań do Redis Streams:

```bash
export REDIS_URL='redis://localhost:6379/0'
export REDIS_TASK_STREAM='agent-gateway.tasks'
```

## Konfiguracja limitów

```bash
export AGENT_MAX_TOOL_CALLS='50'
export AGENT_MAX_BUDGET_USD='2.0'
```

## Oczekiwane roszczenia JWT

```json
{
  "sub": "user-123",
  "tenant_id": "tenant-a",
  "agent_id": "agent-123",
  "permissions": ["tool:repository.read", "tool:repository.create_pr"],
  "roles": ["gateway.agent"],
  "iss": "agent-gateway",
  "aud": "agent-gateway-api",
  "iat": 1766600000,
  "exp": 1766603600
}
```

`tenant_id` musi pochodzić z walidowanego tokenu. Klient nie może użyć pola
`tenant_id` do zmiany kontekstu ani rozszerzenia uprawnień.

## API P0

- `GET /health/live`
- `GET /health/ready`
- `POST /tasks`
- `GET /tasks/{task_id}`
- `POST /tasks/{task_id}/cancel`
- `POST /admin/tasks/{task_id}/cancel`
- `POST /tasks/{task_id}/tools/execute`
- `GET /audit`

Wszystkie operacje poza endpointami health wymagają poprawnego bearer token.
Każde narzędzie przechodzi przez default-deny policy engine.

## Gateway -> Worker integration

Gateway can use PostgreSQL by setting `GATEWAY_DATABASE_URL`. The Docker
Gateway image requires persistent mode and reports not-ready until PostgreSQL
and the Ed25519 task-context signer are configured. The in-memory store remains
for local P0 unit tests only.

In PostgreSQL mode, tenant and agent identifiers in the validated JWT must be
UUIDs present in the database. `POST /tasks/{task_id}/tools/execute` checks the
JWT permission and tenant tool policy, signs a short-lived task context, then
commits the execution, context, and Outbox event together. Redis carries only
identifiers. The Worker reloads the context under RLS, rechecks the current
policy, and persists the result; retrieve it with
`GET /tasks/{task_id}/executions/{execution_id}`.

The first implemented tool is `math.add`, with exactly two finite numeric
arguments named `left` and `right`; its result is a decimal string. It has no
external side effects. `system.noop` remains available for transport tests.
All other tools are denied until a handler and its least-privilege controls are
implemented.

End-to-end integration checks run against the PostgreSQL 16 / Redis 7 test
environment in [`agent_gateway_p02/agent_gateway_p01`](./agent_gateway_p02/agent_gateway_p01):

```bash
cd agent_gateway_p02/agent_gateway_p01
docker compose --profile test run --build --rm tests
```

For a local Gateway/Worker run, first provision the tenant, agent, and enabled
tool policy, then provide the Gateway's `TASK_CONTEXT_PRIVATE_KEY_PEM` and
`TASK_CONTEXT_KEY_ID` and the matching Worker `TASK_CONTEXT_PUBLIC_KEYS_JSON`
through an approved local secret mechanism. Never commit private keys or deploy
the example Compose credentials.

## Testy

```bash
pytest -q tests/security/test_gateway_p0.py
```

Aktualne kryterium P0:

- błędny lub wygasły token: 401,
- niedozwolone narzędzie lub brak permission: 403,
- cross-tenant read/cancel: 404,
- przekroczenie limitu, anulowanie lub błąd policy engine: 409/403,
- ponowne dostarczenie narzędzia z tym samym idempotency key nie zwiększa liczników.

## Observability i operacje

Przykładowe konfiguracje i procedury są dokumentacją projektową, nie gotowym
wdrożeniem produkcyjnym:

- [Collector OTLP](./otel-collector.yaml) — przykład z mTLS; backend śladów i logów
  wymaga zatwierdzenia, a exporter `debug` nie może odbierać danych wrażliwych.
- [Reguły alertów](./prometheus-alerts.yaml) i [testy syntetyczne](./prometheus-alerts.test.yaml)
  — nazwy metryk, progi i klasyfikacja wymagają weryfikacji względem działającej usługi i SLO.
- [Runbook alertów](./runbook-alerts.md), [checklista staging](./STAGING-CHECKLIST.md),
  [checklista mTLS](./MTLS-TEST-CHECKLIST.md) i
  [procedura rollbacku](./STAGING-ROLLBACK.md).
- [Walidacja CI](./.github/workflows/observability-validation.yml) nie wdraża
  usługi ani nie wykonuje rollbacku.
