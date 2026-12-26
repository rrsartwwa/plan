#!/usr/bin/env bash
set -euo pipefail

# Read-only staging rollback rehearsal. No rollback is performed.
NAMESPACE="${NAMESPACE:-}"
RELEASE="${RELEASE:-}"
DEPLOYMENT="${DEPLOYMENT:-}"
EXPECTED_CONTEXT="${EXPECTED_CONTEXT:-}"

if [[ -z "$NAMESPACE" || -z "$RELEASE" || -z "$DEPLOYMENT" || -z "$EXPECTED_CONTEXT" ]]; then
  echo 'NOT RUN: set NAMESPACE, RELEASE, DEPLOYMENT and EXPECTED_CONTEXT explicitly' >&2
  exit 2
fi

case "$NAMESPACE" in
  *prod*|default|kube-system)
    echo 'BLOCKED: namespace is not approved for staging rehearsal' >&2
    exit 3
    ;;
  *staging*)
    ;;
  *)
    echo 'BLOCKED: namespace must explicitly identify staging' >&2
    exit 3
    ;;
esac

for tool in kubectl helm; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "NOT RUN: missing $tool" >&2
    exit 2
  fi
done

context="$(kubectl config current-context)"
if [[ "$context" != "$EXPECTED_CONTEXT" ]]; then
  echo 'BLOCKED: current kube context does not match EXPECTED_CONTEXT' >&2
  exit 3
fi

printf 'Context: %s\nNamespace: %s\nRelease: %s\n' "$context" "$NAMESPACE" "$RELEASE"
if ! kubectl auth can-i get deployments -n "$NAMESPACE" | grep -qx yes; then
  echo 'BLOCKED: current identity cannot read deployments in the staging namespace' >&2
  exit 3
fi

helm -n "$NAMESPACE" history "$RELEASE"
kubectl -n "$NAMESPACE" get deployment "$DEPLOYMENT" -o wide
kubectl -n "$NAMESPACE" rollout status "deployment/$DEPLOYMENT" --timeout=60s

printf '\nPASS: read-only preflight. No rollback executed.\n'
printf 'NEXT: identify an approved known-good revision and use the authorized staging pipeline.\n'
