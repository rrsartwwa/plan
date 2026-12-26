# Agent Gateway P0.1: database, RLS and Worker integration scaffold

## Local testing

```bash
docker compose up -d postgres redis
docker compose --profile test run --rm tests
docker compose up --build worker
```

Compose credentials are deliberately local-only and must never be deployed outside an isolated test environment. Database init scripts execute only on first initialization of an empty data directory.

## Components
- `migrations/001_up.sql` and `001_down.sql`: PostgreSQL schema, RLS and destructive down migration.
- `docker/002_roles.sql`: restricted local runtime DB role.
- `tests/test_rls.py`: seeded two-tenant tests for SELECT, UPDATE, INSERT, DELETE, missing context and RLS flags.
- `worker/main.py`: Redis consumer group with ACK-after-commit, fail-closed `system.noop` handler, audit record and graceful SIGTERM.
- `diagrams/sequence.mmd`: end-to-end sequence.

## Production blockers (NOT PRODUCTION READY)
- No real tool is authorized. `system.noop` is the only execution path and is a no-side-effect demonstration.
- No transactional outbox publisher, task admission API, durable policy service, signed context, consumer pending-entry recovery, DLQ, leases or retries.
- No transactional budget reservation/settlement, real cancellation propagation or immutable audit export.
- No full OTEL, workload identity, secret manager, Kubernetes manifests or load/DR tests.
- Cross-tenant test fixtures are created with test-only admin access; never ship that credential to Worker.
- SQL migration and tests were syntax-reviewed but require Docker/PostgreSQL execution for PASS.
- `001_down.sql` deletes data and must not be run on production without a controlled recovery plan.
