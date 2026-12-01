#!/usr/bin/env bash
set -u

# 복구는 한 계층만 보고 선언하지 않는다. VM/노드/복제본/HTTP/경보를 함께 확인한다.
MASTER_IP="${MASTER_IP:-192.168.64.8}"
APP_URL="${APP_URL:-http://${MASTER_IP}:30081/api/test}"
APP_HOST="${APP_HOST:-app.infra-ops.local}"
PROMETHEUS_URL="${PROMETHEUS_URL:-http://${MASTER_IP}:30090}"
ALERTMANAGER_URL="${ALERTMANAGER_URL:-http://${MASTER_IP}:30093}"
failures=0

check_command() {
  local label="$1"
  shift
  if "$@"; then
    printf '[OK]   %s\n' "$label"
  else
    printf '[FAIL] %s\n' "$label"
    failures=$((failures + 1))
  fi
}

check_command "세 Kubernetes Node가 Ready" bash -c \
  '[[ "$(kubectl get nodes --no-headers 2>/dev/null | awk '\''$2 != "Ready" {bad++} END {print bad+0}'\'')" == "0" ]] && [[ "$(kubectl get nodes --no-headers 2>/dev/null | wc -l | tr -d " ")" == "3" ]]'

check_command "애플리케이션 가용 복제본 2/2" bash -c \
  '[[ "$(kubectl get deployment monitoring-app -n application -o jsonpath="{.status.availableReplicas}/{.spec.replicas}" 2>/dev/null)" == "2/2" ]]'

check_command "Ingress를 통한 애플리케이션 HTTP 2xx" \
  curl --fail --silent --show-error --max-time 5 -H "Host: ${APP_HOST}" "$APP_URL"
check_command "Prometheus Ready" curl --fail --silent --show-error --max-time 5 "${PROMETHEUS_URL}/-/ready"
check_command "Alertmanager Ready" curl --fail --silent --show-error --max-time 5 "${ALERTMANAGER_URL}/-/ready"

active_alerts="$(curl --fail --silent --show-error --max-time 5 "${ALERTMANAGER_URL}/api/v2/alerts?active=true&silenced=false&inhibited=false" 2>/dev/null || echo 'unavailable')"
if [[ "$active_alerts" == "[]" ]]; then
  echo "[OK]   활성 Alertmanager 경보 없음"
else
  echo "[WARN] 활성 경보를 직접 확인하세요: ${ALERTMANAGER_URL}/#/alerts"
fi

if (( failures > 0 )); then
  printf '\n복구 조건 %d개가 충족되지 않았습니다. 아직 RESOLVED로 선언하면 안 됩니다.\n' "$failures"
  exit 1
fi

echo
echo "핵심 복구 조건이 충족됐습니다. Zabbix Host availability와 Alertmanager active 경보 해제도 확인한 뒤 최종 복구로 기록하세요."
