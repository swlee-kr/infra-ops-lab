#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MASTER_IP="${MASTER_IP:-192.168.64.8}"
URL="${1:-http://${MASTER_IP}:30080/api/test}"
HOST_HEADER="${HOST_HEADER:-}"
REQUESTS="${REQUESTS:-600}"
INTERVAL="${INTERVAL:-0.1}"
TIMEOUT="${TIMEOUT:-3}"
SCENARIO="${SCENARIO:-manual-test}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUTPUT="${OUTPUT:-${PROJECT_ROOT}/docs/results/${SCENARIO}-${STAMP}.csv}"

args=(
  --url "$URL"
  --requests "$REQUESTS"
  --interval "$INTERVAL"
  --timeout "$TIMEOUT"
  --progress-every 50
  --output "$OUTPUT"
)

if [[ -n "$HOST_HEADER" ]]; then
  args+=(--host-header "$HOST_HEADER")
fi

python3 "${PROJECT_ROOT}/automation/service_test.py" "${args[@]}"
