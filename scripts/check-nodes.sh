#!/usr/bin/env bash
set -euo pipefail

# Kubernetes 관리자 kubeconfig가 있는 k8s-master에서 실행한다.
command -v kubectl >/dev/null 2>&1 || {
  echo "kubectl을 찾을 수 없습니다. k8s-master에서 실행하거나 KUBECONFIG를 설정하세요." >&2
  exit 1
}

echo "=== Nodes ==="
kubectl get nodes -o wide

echo
echo "=== Application ==="
kubectl get deployment,pods,service,endpointslice -n application -o wide

echo
echo "=== Monitoring ==="
kubectl get deployment,pods,service -n monitoring -o wide

echo
echo "=== Recent warning events ==="
kubectl get events --all-namespaces \
  --field-selector type=Warning \
  --sort-by=.metadata.creationTimestamp | tail -20
