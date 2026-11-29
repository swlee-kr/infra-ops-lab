#!/usr/bin/env bash
set -euo pipefail

# CPU 과부하 시나리오 전용. 반드시 시험 대상 Worker VM 안에서 실행한다.
DURATION="${1:-360}"
WORKERS="${2:-2}"

if [[ ! "$DURATION" =~ ^[1-9][0-9]*$ ]] || [[ ! "$WORKERS" =~ ^[1-9][0-9]*$ ]]; then
  echo "사용법: $0 [지속시간_초] [CPU_worker수]" >&2
  exit 2
fi

if [[ "$(hostname)" == "k8s-master" ]]; then
  echo "안전상 Control Plane에서는 CPU 부하 시험을 실행하지 않습니다." >&2
  exit 1
fi

echo "대상=$(hostname), CPU workers=${WORKERS}, duration=${DURATION}s"
echo "이 명령은 지정 시간 동안 CPU 부하를 만들고 자동 종료합니다. Ctrl+C로도 중단할 수 있습니다."

if command -v stress-ng >/dev/null 2>&1; then
  echo "부하 생성기=stress-ng"
  exec stress-ng --cpu "$WORKERS" --timeout "${DURATION}s" --metrics-brief
fi

# 새 패키지를 설치할 수 없는 학습 환경에서는 coreutils의 yes를 CPU worker로 사용한다.
# 생성한 PID만 기록하고 종료 시 해당 PID만 정리해 다른 프로세스를 건드리지 않는다.
command -v yes >/dev/null 2>&1 || {
  echo "stress-ng와 yes가 모두 없어 CPU 부하를 생성할 수 없습니다." >&2
  exit 1
}

echo "부하 생성기=yes (stress-ng 미설치 fallback)"
pids=()

cleanup() {
  local pid
  for pid in "${pids[@]}"; do
    kill "$pid" 2>/dev/null || true
  done
  for pid in "${pids[@]}"; do
    wait "$pid" 2>/dev/null || true
  done
}

trap cleanup EXIT INT TERM

for ((worker = 1; worker <= WORKERS; worker++)); do
  yes >/dev/null &
  pids+=("$!")
done

sleep "$DURATION"
cleanup
trap - EXIT INT TERM
echo "CPU 부하 종료 및 생성 프로세스 정리 완료"
