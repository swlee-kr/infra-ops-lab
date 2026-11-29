#!/usr/bin/env bash
set -u

# Mac에서 실행하는 전체 진입점 점검이다. 상태를 변경하지 않는다.
MASTER_IP="${MASTER_IP:-192.168.64.8}"
APP_URL="${APP_URL:-http://${MASTER_IP}:30080/api/version}"
PROMETHEUS_URL="${PROMETHEUS_URL:-http://${MASTER_IP}:30090/-/ready}"
GRAFANA_URL="${GRAFANA_URL:-http://${MASTER_IP}:30030/api/health}"
ALERTMANAGER_URL="${ALERTMANAGER_URL:-http://${MASTER_IP}:30093/-/ready}"
LOKI_URL="${LOKI_URL:-http://${MASTER_IP}:30100/ready}"
ZABBIX_URL="${ZABBIX_URL:-http://127.0.0.1:8081/}"

failures=0

check_http() {
  local name="$1"
  local url="$2"
  local code

  code="$(curl --silent --show-error --max-time 5 --output /dev/null --write-out '%{http_code}' "$url" 2>/dev/null || true)"
  if [[ "$code" =~ ^2 ]]; then
    printf '[OK]   %-14s HTTP %s  %s\n' "$name" "$code" "$url"
  else
    printf '[FAIL] %-14s HTTP %s  %s\n' "$name" "${code:-000}" "$url"
    failures=$((failures + 1))
  fi
}

check_http "Application" "$APP_URL"
check_http "Prometheus" "$PROMETHEUS_URL"
check_http "Grafana" "$GRAFANA_URL"
check_http "Alertmanager" "$ALERTMANAGER_URL"
check_http "Loki" "$LOKI_URL"
check_http "Zabbix Web" "$ZABBIX_URL"

if (( failures > 0 )); then
  printf '\n%d개 진입점이 응답하지 않습니다. VM, Kubernetes Pod, Service 순서로 확인하세요.\n' "$failures"
  exit 1
fi

printf '\n모든 외부 진입점이 응답합니다. 이것은 서비스 접근성 확인이며 내부 Pod 상태 확인은 check-nodes.sh가 담당합니다.\n'
