# GitHub Actions — secrets and identity (Agent Gateway P0)

## Policy

- Validation workflows for pull requests require **no Kubernetes credentials or OTLP private keys**.
- Prefer OIDC federation and short-lived cloud credentials for separately approved staging deployment workflows.
- Use the GitHub Environment `staging` with required reviewers, branch restrictions and least-privilege service identity.
- Keep private keys and CA material in an approved secrets manager (for example, External Secrets Operator); never commit `.env`, kubeconfig, tokens or certificates containing private keys.
- Never print secrets or enable shell tracing (`set -x`) in credential-bearing jobs.

## GitHub UI

1. Repository → Settings → Environments → New environment → `staging`.
2. Configure required reviewers and deployment branch policy.
3. Repository → Settings → Secrets and variables → Actions: use environment secrets only if OIDC is unavailable and security approves an exception.
4. Example **names only**, not values: `STAGING_KUBECONFIG` (discouraged fallback), `OTLP_CLIENT_CERT`, `OTLP_CLIENT_KEY`, `OTLP_CA_CERT`. Prefer secret-manager mounts over long-lived values.
5. Store non-sensitive settings (namespace, release name, region) as environment **variables**, not secrets.
6. Rotate credentials and audit access after incidents; never expose values in PR validation jobs.

## GitHub CLI (operator commands; not executed by this workflow)

```bash
gh auth status
gh secret list --env staging
# Only if security explicitly approves a long-lived fallback:
# gh secret set --env staging STAGING_KUBECONFIG < /secure/staging-kubeconfig
```

## OIDC alternative

- Restrict cloud-side trust to the repository, branch/workflow and `staging` environment.
- Grant `id-token: write` only to a dedicated deployment job; keep validation at `contents: read`.
- Acquire a short-lived token using the approved cloud action, then authenticate to staging with least-privilege RBAC.
- No cloud provider or trust policy is assumed by this template.

## Validation checklist

- [ ] No secret appears in Git, workflow YAML, logs or artifacts.
- [ ] Pull requests from forks cannot access staging identity.
- [ ] Staging environment has reviewers and branch protection.
- [ ] OIDC trust claims and RBAC are reviewed.
- [ ] Rotation, revocation and incident response are tested.

References: [GitHub Actions secrets](https://docs.github.com/actions/how-tos/security-for-github-actions/security-guides/using-secrets-in-github-actions) and [GitHub OIDC](https://docs.github.com/actions/security-for-github-actions/security-hardening-your-deployments/about-security-hardening-with-openid-connect).
