# Pod Failure Incident

통합 재시험일: 2026-11-27
초기 실험일: 2026-09-22
관련 요구사항: `AGENTS.md` 24번 Pod Failure

## 1. Normal State

- Namespace: `application`
- Deployment: `monitoring-app`
- Desired/Available replicas: `2/2`
- 배치: worker1과 worker2에 Pod 1개씩 분산
- Service는 readiness probe를 통과한 Endpoint에만 트래픽 전달
- 통합 재시험 기준선: 20건 중 20건 성공

```text
Average Latency: 12.987 ms
p95 Latency:     36.572 ms
Maximum Latency: 110.306 ms
```

## 2. Failure Injection

연속 HTTP 측정을 시작한 뒤 worker1의 애플리케이션 Pod 하나만 삭제했다.

```bash
kubectl delete pod monitoring-app-85bfc7fddb-cxnxq \
  -n application \
  --wait=false
```

삭제 시각은 `2026-11-27T01:34:05+09:00`이다. Control Plane, Worker VM, Service, Deployment는 변경하지 않았다.

## 3. Detection

Pod watch에서 다음 상태 변화를 확인했다.

```text
기존 Pod: Running -> Terminating -> Error -> removed
신규 Pod: Pending -> ContainerCreating -> Running 0/1 -> Running 1/1
```

Deployment의 ReplicaSet은 desired state인 replica 2개를 맞추기 위해 새 Pod `monitoring-app-85bfc7fddb-8657g`를 worker1에 생성했다. 신규 Pod가 Ready가 되기까지 약 22초가 걸렸다.

## 4. Alert

`ApplicationReplicasUnavailable` 경보는 일시적인 배포 변화에 따른 alert fatigue를 막기 위해 2분 지속 조건을 사용한다. 이번 감소 구간은 약 22초였으므로 Firing으로 전환되지 않았다.

이는 경보 누락이 아니라 의도한 설계 결과다. 짧은 Pod 교체는 Kubernetes 자가 복구로 처리하고, 2분 이상 replica 부족이 지속되는 장애만 운영자 경보 대상으로 삼는다.

## 5. Service Impact

장애 전후를 포함해 0.1초 간격으로 900건을 측정했다.

```text
Total Requests:      900
Successful Requests: 900
Failed Requests:     0
Success Rate:        100.00%
Average Latency:     12.730 ms
p95 Latency:         42.102 ms
Maximum Latency:     679.533 ms
```

응답 Pod 분포:

```text
worker2의 기존 Pod: 540건
삭제 전 worker1 Pod: 120건
새 worker1 Pod:      240건
```

이번 측정 구간에서는 다른 Worker의 정상 replica가 트래픽을 이어받아 HTTP 실패가 발생하지 않았다. 단, 이 결과를 모든 환경에서의 무중단 보장으로 확대하지 않는다.

## 6. Investigation

다음 계층을 순서대로 확인했다.

1. Deployment의 desired/available replica
2. 기존 Pod의 종료와 신규 Pod 생성
3. 신규 Pod의 배치 노드와 IP
4. readiness 통과 여부
5. 요청별 HTTP status, latency, 응답 Pod
6. Prometheus 경보의 지속 시간 조건

신규 Pod는 worker1의 `10.244.1.24`로 생성됐고 Ready 이후 실제 요청 240건을 처리했다.

## 7. Evidence

- [정상 기준선 CSV](../results/pod-failure-normal-baseline-20261127-013325.csv)
- [장애 중 연속 HTTP CSV](../results/pod-failure-service-impact-20261127.csv)
- [HTTP 측정 자동화](../../automation/service_test.py)
- [Prometheus alert rule](../../monitoring/prometheus/alerts.yml)

CSV에는 각 요청의 timestamp, HTTP status, latency, 응답 Pod, 버전이 보존돼 있다.

## 8. Root Cause

직접 원인은 자가 복구와 서비스 연속성을 검증하기 위해 운영자가 실행한 통제된 Pod 삭제다. 애플리케이션 자체 결함이나 Worker 장애가 원인은 아니다.

## 9. Remediation

수동 재시작은 하지 않았다. ReplicaSet 컨트롤러가 선언된 replica 수를 복구했고, readiness probe를 통과한 뒤 Service Endpoint에 새 Pod를 등록했다.

## 10. Recovery

```text
Pod 삭제
-> available replica 일시 감소
-> ReplicaSet이 신규 Pod 생성
-> worker1에 스케줄링
-> 컨테이너 시작
-> readiness 통과
-> Service Endpoint 등록
-> replica 2/2 복구
```

## 11. Verification

- 두 Pod 모두 `Running 1/1`
- worker1과 worker2에 하나씩 분산
- 연속 요청 `900/900` 성공
- 신규 Pod가 실제 요청 240건 처리
- 2분 지속 조건 전에 replica 2/2로 복구
- 불필요한 Firing 경보 없음

## 12. Lessons Learned

- Pod 자체가 아니라 Deployment의 선언된 상태가 자가 복구를 만든다.
- readiness probe는 새 Pod가 준비되기 전에 트래픽을 받지 않도록 보호한다.
- 다른 Worker의 정상 replica가 복구 구간의 서비스 연속성을 제공한다.
- 짧은 변동을 즉시 경보로 만들면 alert fatigue가 생기므로 지속 조건이 필요하다.
- 가용성은 Pod 화면이 아니라 실제 HTTP 요청으로 증명해야 한다.
- 초기 2026-09-22 실험은 `1,800건 중 1,799건 성공(99.94%)`이었다. 당시 단일 `Connection refused`를 숨기지 않고 기록한 뒤, 현재 구성으로 통합 재시험해 `900/900`을 확인했다.

## Historical Comparison

| 실험 | 성공 | 실패 | 해석 |
|---|---:|---:|---|
| 2026-09-22 초기 | 1,799/1,800 | 1 | 무중단으로 주장하지 않음 |
| 2026-11-27 통합 재시험 | 900/900 | 0 | 해당 측정 구간 서비스 연속성 확인 |
