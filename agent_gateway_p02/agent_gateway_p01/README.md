# Agent Gateway P0.4: Outbox Publisher, execution leases and fencing

## Local testing

```bash
docker compose up -d postgres redis
docker compose --profile test run --build --rm tests
docker compose up --build worker
```

Compose credentials are deliberately local-only and must never be deployed outside an isolated test environment. Database init scripts execute only on first initialization of an empty data directory.

## Components
- `migrations/001_up.sql` and `001_down.sql`: PostgreSQL schema, RLS and destructive down migration.
- `migrations/002_up.sql` through `005_up.sql`: retry/outbox metadata, signed execution context, tenant policies, request/result payloads, task idempotency, Outbox leases and execution fencing tokens.
- `docker/002_roles.sql`, `docker/004_worker_role.sql` and `docker/005_publisher_role.sql`: separate Gateway, Worker and Publisher DB roles with bounded grants; none has DELETE or `BYPASSRLS`.
- `docker/003_test_delete_role.sql`: local-only, non-login role used to exercise DELETE RLS; never use it in production.
- Root `agent_gateway/`: the existing FastAPI API now uses `PostgresGatewayStore` when `GATEWAY_DATABASE_URL` is configured and signs context through `agent_gateway/context_signer.py`.
- `worker/task_context.py`: Worker-side EdDSA verifier with fixed algorithm, `kid` allowlist, issuer/audience, time claims, and task/tenant/execution binding.
- `tests/test_rls.py`: two-tenant SELECT/UPDATE/INSERT, missing-context and DELETE RLS tests.
- `publisher/main.py`: separate Outbox process using `FOR UPDATE SKIP LOCKED`, committed claim leases, Redis `XADD`, fenced DB finalization and exponential retry with jitter.
- `worker/main.py`: Redis consumer group, PostgreSQL-authoritative context, bounded `XAUTOCLAIM`, execution lease/fencing, `math.add` and `system.noop`, audit and graceful SIGTERM.
- `diagrams/sequence.mmd`: end-to-end sequence.

## Production blockers (NOT PRODUCTION READY)
- Gateway admission and context issuance now have a local PostgreSQL/Redis E2E test, but production IdP integration and managed Ed25519 key rotation are not implemented.
- `math.add` is a deterministic, side-effect-free example, not a production business integration. All other tools are denied until separately reviewed handlers and credentials exist.
- Publisher lease/fencing, bounded retry with jitter, and Worker execution fencing are implemented and covered by local PostgreSQL/Redis tests; full reconciliation, lease renewal and safe DLQ replay are still missing.
- No external side-effect reconciliation, real cost settlement, distributed cancellation or immutable audit export.
- No full OTEL, workload identity, secret manager, Kubernetes manifests or load/DR tests.
- Cross-tenant test fixtures are created with test-only admin access; never ship that credential to Worker.
- `001_down.sql` deletes data and must not be run on production without a controlled recovery plan.

## P0.2 additions
- `migrations/002_up.sql` / `002_down.sql`: retry counters, reserved cost, retry schedule and outbox indexes.
- `worker/main.py`: atomic conditional budget reservation, unique reservation per execution, settlement, retry scheduling and Redis consumer.
- `tests/test_e2e.py`: real PostgreSQL + Redis tests for duplicate execution, budget settlement, outbox and DLQ.

```bash
docker compose up -d postgres redis
docker compose --profile test run --build --rm tests
docker compose up --build -d worker
```

## P0.3 Signed Task Context and tool authorization

1. The authenticated FastAPI Gateway calls `agent_gateway.context_signer.sign_task_context` only after authorization and supplies a short-lived Ed25519 private key held outside Git.
2. The Gateway stores the resulting compact JWS in `tool_executions.signed_task_context` in the same transaction as the execution and Outbox event.
3. Redis carries identifiers only. The Worker loads the current execution and signed context from PostgreSQL under the transaction-local tenant RLS context.
4. The Worker verifies the explicit `AGW-Task+JWT` type, `EdDSA`, `kid`, issuer, audience, `iat`/`nbf`/`exp`, context version, and tenant/task/execution identifiers. It then checks agent binding, current tenant tool policy/version, signed permissions, and `allowed_tools` before reserving budget.
5. PostgreSQL execution state and row locks, not one-time `jti` consumption, provide replay safety. A redelivery of a completed execution is terminal and does not repeat budget effects.
6. If the context expires or verifier key configuration is unavailable, the Worker leaves the message pending. The Gateway can refresh the stored context; `XAUTOCLAIM` then retries using the database's current context.

Before starting the Worker, configure the issuer, audience and JSON map of `kid` to Ed25519 public PEM through the runtime environment/secret configuration. The private key must be available only to the Gateway signer. With no public-key map, the Worker intentionally leaves executions pending.

Worker runtime configuration:

```text
TASK_CONTEXT_ISSUER=agent-gateway
TASK_CONTEXT_AUDIENCE=agent-worker
TASK_CONTEXT_PUBLIC_KEYS_JSON={"key-2026-01":"-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----\n"}
TASK_CONTEXT_MAX_LIFETIME_SECONDS=900
```

Publish a new public key before issuing contexts with its `kid`; keep old public keys until all corresponding queued contexts are expired or refreshed. The private key belongs only to the Gateway. The test image creates an ephemeral key pair; it is not a production key.

The Worker currently implements `system.noop` and `math.add`. `math.add` accepts exactly two finite numeric values and has no external side effect. A tenant policy row and signed permission do not create a handler or authorize any other operation. Production tool handlers require independent least-privilege credentials, review, audit, idempotency, and tests.

## P0.4 Outbox Publisher and execution fencing

- Publisher claims rows in a short PostgreSQL transaction with `SKIP LOCKED`, commits the lease before Redis I/O, and finalizes only if both `lease_owner` and the fencing token still match.
- Redis `XADD` remains at-least-once: a crash after XADD and before DB finalization may publish a duplicate. Worker execution rows and idempotency/budget state prevent a duplicate logical execution from charging twice.
- Publisher retries transient failures with bounded exponential backoff and jitter; attempts beyond the configured cap mark the Outbox row `dead` and emit a DLQ reference.
- Worker claims an execution with a monotonically increasing fencing token. Result, budget and audit are committed only by the active owner while its lease remains valid. An expired context releases only that Worker’s lease and leaves the Redis entry recoverable.

Compose runs `gateway`, `publisher`, `worker`, PostgreSQL and Redis as separate services. Local credentials are demonstration-only. Do not start the production-like services without injecting real external JWT and Ed25519 keys through an approved secret mechanism.

**Remaining reliability/security blockers:** lease renewal for long-running work, a reconciliation controller for stale executions/dead Outbox/budget, atomic policy-revocation fencing for external handlers, safe DLQ replay, production key rotation, real business tools, full OTEL, external side-effect idempotency, Kubernetes, load/DR and backup/restore drills. Publisher fencing protects PostgreSQL state but cannot prevent duplicate Redis XADD or fence a third-party side effect.

The verified local integration suite is run with `docker compose --profile test run --build --rm tests`. The test container sets `PYTHONPATH=/app:/app/p0_tests`; this is only test-runner configuration, not a production runtime setting.

## Verification record

- **Integration:** PASS, 54 tests including FastAPI Gateway → PostgreSQL → dedicated Publisher → Redis Consumer Group → fenced Worker on PostgreSQL 16 and Redis 7.
- **Compose and image builds:** PASS for separate Gateway, Worker runtime and test images.
- **Dependency audit:** PASS, no known vulnerabilities reported by `pip-audit` for the built test image after upgrading base pip.
- **Production readiness:** NO-GO. Local tests do not qualify production keys/rotation, long-running lease renewal, reconciliation, external tools, Kubernetes, OTEL, load, backup/restore or disaster recovery.
