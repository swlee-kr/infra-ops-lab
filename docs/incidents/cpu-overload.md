# Incident: Worker1 CPU Overload

- 실험일: `2026-11-24`
- 대상: `k8s-worker1` (`192.168.64.9`, 2 vCPU, ARM64)
- 상태: `완료 — Zabbix Problem/Resolved 및 서비스 연속성 검증`
- 외부 알림: 프로젝트 범위에서 제외

## 1. Normal State

시험 전 worker1의 load average는 `0.01, 0.04, 0.05`였고 최근 Zabbix CPU 사용률은 약 `1.7~3.5%`였다. `zabbix-agent2`, `kubelet`, `containerd`는 모두 active였으며 Kubernetes Node 3대와 애플리케이션 Pod 2개가 Ready/Running이었다.

정상 `/api/test` 기준선:

- 성공: `20/20` (`100%`)
- 평균: `6.860 ms`
- p95: `6.871 ms`
- 최대: `41.398 ms`

원본: [`cpu-overload-normal-baseline-20261124-153507.csv`](../results/cpu-overload-normal-baseline-20261124-153507.csv)

## 2. Failure Injection

Control Plane이 아닌 worker1에서만 2개의 CPU worker를 390초 실행했다.

```bash
./scripts/cpu-stress.sh 390 2
```

`stress-ng`가 설치되지 않아 스크립트의 `yes` fallback을 사용했다. 스크립트는 생성한 PID만 기록해 지정 시간 후 종료했으며, Master와 worker2에는 부하를 주지 않았다.

## 3. Detection

Linux `ps`에서 두 `yes` 프로세스가 각각 약 `96% CPU`를 사용하는 것을 확인했다. Zabbix `CPU utilization` Item은 1분 간격으로 다음 값을 수집했다.

| 시각(KST) | CPU 사용률 |
|---|---:|
| 15:35:18 | 4.48% |
| 15:36:18 | 53.68% |
| 15:37:18 | 100.00% |
| 15:38:18 | 99.98% |
| 15:39:18 | 99.99% |
| 15:40:18 | 100.00% |
| 15:41:18 | 100.00% |
| 15:42:18 | 97.60% |

첫 부하 구간 표본 `53.68%`는 수집 1분 중 일부만 부하가 걸렸기 때문이다. Trigger 지속 시간은 첫 100% 표본인 `15:37:18`부터 판단했다.

## 4. Alert

Zabbix 기본 Linux Trigger가 실제로 동작했다.

```text
Trigger: Linux: High CPU utilization (over 90% for 5m)
Function: min(5m)
Threshold: {$CPU.UTIL.CRIT}=90
Severity: Warning
Problem event ID: 11624
Problem time: 2026-11-24 15:42:18 KST
```

`min(5m)`은 최근 5분의 최솟값도 90%를 넘어야 Problem이 된다. 외부 알림은 사용하지 않고 Zabbix Event와 Problem/Resolved 상태를 검증했다.

## 5. Service Impact

CPU 시험 전·중·복구 구간에 `/api/test`를 연속 측정했다.

- 요청: `2100`
- 성공: `2100` (`100%`)
- 실패: `0`
- 평균: `6.604 ms`
- p95: `11.533 ms`
- 최대: `66.484 ms`
- worker1 Pod 처리: `980회`
- worker2 Pod 처리: `1120회`

worker1이 CPU 포화 상태였지만 두 Pod 모두 요청을 처리했고 측정 구간의 서비스 실패는 없었다.

원본: [`cpu-overload-service-impact-20261124.csv`](../results/cpu-overload-service-impact-20261124.csv)

## 6. Investigation

조사 순서는 다음과 같았다.

1. `uptime`으로 load average 확인
2. `ps -eo pid,comm,%cpu,%mem --sort=-%cpu`로 CPU 사용 프로세스 확인
3. Zabbix Item 이력으로 실제 수집값 확인
4. Trigger 함수와 매크로로 90%·5분 조건 확인
5. Kubernetes Node·Pod 상태 확인
6. 연속 HTTP CSV로 실제 서비스 영향 측정

CPU 수치만 보고 서비스 중단으로 단정하지 않고 사용자 요청 결과를 별도로 측정했다.

현재 Grafana는 Prometheus와 Loki datasource를 사용하며 Zabbix datasource는 연결하지 않았다. 따라서 worker1 VM 전체 CPU의 탐지·복구 증거는 Zabbix Item과 Event를 사용했고, Grafana에서 VM CPU를 확인했다고 주장하지 않는다.

## 7. Evidence

- 부하 프로세스: `yes` PID 2개, 각각 약 96% CPU
- Zabbix Item ID: `50902`
- Zabbix Trigger ID: `25277`
- Problem Event ID: `11624`
- Recovery Event ID: `11625`
- 통합 복구 상태: [`cpu-overload-recovery-context-20261124.json`](../results/cpu-overload-recovery-context-20261124.json)

## 8. Root Cause

확정 원인은 통제된 시험을 위해 worker1에서 실행한 CPU 부하 프로세스 2개다. `ps`의 프로세스 CPU 사용률과 Zabbix의 97.60~100% 수집값이 같은 시간대에 일치한다.

애플리케이션 자체의 무한 루프나 Kubernetes 장애가 원인이라는 증거는 없었다.

## 9. Remediation

`cpu-stress.sh`의 390초 제한이 끝나면서 스크립트가 자신이 생성한 `yes` PID만 종료했다. 별도의 VM 재부팅, Pod 삭제 또는 서비스 재시작은 수행하지 않았다.

## 10. Recovery

부하 종료 후 다음 Zabbix 수집 시점에 CPU가 정상화됐다.

```text
Recovery event ID: 11625
Recovery time: 2026-11-24 15:43:18 KST
CPU utilization: 2.05%
Next sample: 1.72%
```

Trigger는 같은 시각 `Resolved`로 전환됐다.

## 11. Verification

복구 후 다음을 확인했다.

- 시험용 `yes` 프로세스 없음
- `zabbix-agent2`: active
- `kubelet`: active
- `containerd`: active
- `/api/test`: `20/20` 성공
- 평균: `6.029 ms`
- p95: `6.812 ms`
- 두 Pod 모두 요청 처리

원본: [`cpu-overload-post-recovery-20261124-154443.csv`](../results/cpu-overload-post-recovery-20261124-154443.csv)

## 12. Lessons Learned

- Zabbix의 1분 수집 주기 때문에 부하 시작 직후 표본은 부분 구간 평균이 될 수 있다.
- `min(5m)`은 단순히 한 번 90%를 넘는 것이 아니라 5분 내내 임계값을 넘어야 한다.
- CPU 포화와 서비스 중단은 같은 의미가 아니므로 HTTP 성공률과 지연을 별도로 측정해야 한다.
- replica를 서로 다른 Worker에 배치하면 한 Worker의 자원 저하 시 서비스 연속성에 유리하다.
- 자동 종료와 PID 제한 정리를 포함한 실패 주입 스크립트가 수동 프로세스 종료보다 안전하다.
- 복구는 CPU 값뿐 아니라 프로세스, 핵심 서비스, Kubernetes 상태, HTTP 요청을 함께 확인해야 한다.
