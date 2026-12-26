# Agent Gateway P0 — staging rollback runbook

**Scope:** staging only. **Operator:** authorized platform/on-call engineer. **Approval:** required by change policy.

## Triggers

Failed readiness, increased 5xx/latency, broken OTLP mTLS, missing metrics, unexpected security exposure, or failed release gate.

## 1. Freeze and assess

1. Declare a staging incident; capture change ID, deployed image digest, Helm release revision, time and affected components.
2. Stop further staging promotion in the approved pipeline. Notify service/security owners if certificates or policy are involved.
3. Preserve logs, traces, Prometheus alert state and rollout events. Do not copy secrets into incident tickets.

## 2. Choose rollback target

1. Identify the last known-good staging revision, image digests, configuration, secret references and schema compatibility.
2. Verify database migrations and Redis Streams consumer changes are backward-compatible. Do not roll back irreversible migrations automatically.
3. Confirm the prior revision is security-approved and its certificates remain valid.

## 3. Execute through approved staging CI/CD

Prefer the existing approved rollback job with a verified release/revision. If the approved procedure permits manual Helm rollback, an authorized operator may use:

```bash
helm -n <namespace> history <release>
helm -n <namespace> rollback <release> <known-good-revision> --wait --timeout 5m
kubectl -n <namespace> rollout status deployment/<deployment> --timeout=5m
```

These are operator examples, not commands executed by Copilot. Do not run against production. Do not use `git reset --hard`, unapproved `git push`, or bypass signature/TLS checks.

## 4. Verify recovery

- [ ] Pods are ready; image digest and config match the approved target.
- [ ] An authorized mTLS client can export; an unauthorized client is rejected.
- [ ] Prometheus target and critical metrics are present.
- [ ] Error ratio, latency and worker backlog return to approved baseline.
- [ ] Redis Streams pending entries and PostgreSQL state are consistent; no lost/duplicated jobs.
- [ ] Alertmanager route and on-call notifications remain operational.

## 5. Escalate / stop conditions

- **P0 BLOCKER:** irreversible schema change, invalid certificates, security-policy regression, unknown rollback target, or failed data-integrity check. Stop and escalate.
- If rollback fails, preserve evidence, prevent further changes and use the approved incident response path. Do not improvise destructive recovery.

## 6. Close

Record rollback revision, operator/approval, commands and output, recovery SLI evidence, unresolved risks and follow-up issue. Mark PASS/FAIL/NOT RUN explicitly.

## Read-only rehearsal

Run only from an authorized staging context. The script does **not** execute Helm rollback. Supply the exact expected kube context after verifying it with the platform owner:

```bash
NAMESPACE=agent-gateway-staging \
RELEASE=agent-gateway \
DEPLOYMENT=agent-gateway \
EXPECTED_CONTEXT=<verified-staging-context> \
bash staging-rollback-test.sh
```

PASS means read-only preflight and release inspection succeeded, not that rollback or recovery was exercised. A full drill requires approved CI/CD execution and data-integrity verification.
