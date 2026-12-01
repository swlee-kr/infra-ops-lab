# Incident: Worker1 VM Failure

- 시험 일자: `2026-12-01`
- 대상: `k8s-worker1` (`192.168.64.9`)
- 결과: `완료 — 복구 검증 포함`
- 서비스 판정: `2,385/2,400 성공(99.38%), 무중단 아님`

## 1. Normal State

시험 전 세 Node가 Ready였고 `monitoring-app` replica 2개가 worker1과 worker2에 하나씩 배치됐다. 두 Pod가 EndpointSlice에서 Ready였고 Ingress 기준선은 `200/200` 성공, worker2 103건·worker1 97건이었다. Zabbix 세 Host interface도 `availability=1`, Alertmanager active alert는 0건이었다.

## 2. Failure Injection

UTM VM UUID와 IP를 다시 확인한 뒤 **worker1 VM만** 중단했다. Control Plane과 worker2는 그대로 유지했다. UTM stop 명령 완료 시각은 `12:07:28 KST`였으며, VM 종료 효과는 명령이 완료되기 전부터 발생했다.

영향은 worker1의 애플리케이션 Pod, Zabbix Agent, kubelet, containerd, node metric 수집 중단이었다. 복구 방법은 동일 UUID의 VM을 다시 시작하는 것으로 미리 정했다.

## 3. Detection

| 시각(KST) | 관측 |
|---|---|
| 12:07:14.660 | 연속 HTTP 시험의 첫 timeout |
| 12:08:01.547 | 마지막 timeout |
| 12:08:03 | worker1 `Unknown(NodeStatusUnknown)`, available replica `1/2`, worker1 Endpoint `ready=false` |
| 12:09:27~12:09:42 | worker1 kubelet·cadvisor·resource target down 경보 시작 |
| 12:10:20 | Zabbix Agent unavailable Problem |
| 12:10:27 | `KubernetesNodeNotReady`, `ApplicationReplicasUnavailable` Firing |
| 12:10:33 | Zabbix ICMP unreachable Problem |

Node failure는 즉시 판정되지 않았다. VM이 응답하지 않는 동안에도 Kubernetes가 상태를 갱신하기 전까지 기존 Endpoint가 잠시 Ready로 남았다.

## 4. Alert

Alertmanager에서 다음 경보를 확인했다.

- `PrometheusTargetDown`: kubelet, cadvisor, resource target
- `KubernetesNodeNotReady`
- `ApplicationReplicasUnavailable`

Zabbix에서는 `Linux: Zabbix agent is not available (for 3m)`와 `Infrastructure: host is unreachable by ICMP for 3m`이 각각 Problem으로 생성됐다. 외부 메시지 채널은 프로젝트 범위에서 제외했기 때문에 Web UI와 API의 active/problem 수명주기로 검증했다.

## 5. Service Impact

Ingress 경로로 2,400건을 계속 전송한 결과다.

| 항목 | 결과 |
|---|---:|
| 총 요청 | 2,400 |
| 성공 | 2,385 |
| 실패 | 15 |
| 성공률 | 99.38% |
| 평균 지연 | 33.878 ms |
| p95 지연 | 17.979 ms |
| 최대 지연 | 3,015.599 ms |
| worker2 Pod 처리 | 2,015 |
| worker1 Pod 처리 | 370 |

15건은 worker1 종료 효과가 발생한 뒤 Node/Endpoint 상태가 갱신되기 전 전환 구간의 timeout이다. worker1 Endpoint가 제외된 뒤에는 worker2의 기존 healthy replica가 서비스를 계속했다. 따라서 이 실험을 zero downtime으로 표현하지 않는다.

## 6. Investigation

계층별 증거를 다음 순서로 확인했다.

1. HTTP CSV에서 실패 시각과 timeout 범위를 확인
2. `kubectl get nodes`에서 worker1 `Unknown` 확인
3. Deployment available replica `1/2` 확인
4. EndpointSlice에서 worker1 `ready=false`, worker2 `ready=true` 확인
5. Prometheus에서 worker1의 세 target `up=0` 확인
6. Alertmanager active alert와 Zabbix Problem 발생 시각 확인
7. UTM에서 대상 VM이 중단 상태임을 확인

## 7. Evidence

- [정상 Ingress 기준선 CSV](../results/ingress-normal-baseline-20261201.csv)
- [장애 중 연속 HTTP CSV](../results/worker1-vm-failure-ingress-20261201.csv)
- [장애 context JSON](../results/worker1-vm-failure-context-20261201.json)
- [복구 후 HTTP CSV](../results/worker1-vm-recovery-ingress-20261201.csv)
- [복구 context JSON](../results/worker1-vm-recovery-context-20261201.json)

## 8. Root Cause

의도적으로 worker1 VM을 중단한 것이 직접 원인이다. 서비스 실패 15건의 기술적 원인은 hard node failure 직후 Kubernetes가 Node heartbeat 유실을 판정하고 Endpoint readiness를 갱신하기까지의 시간 동안 도달 불가능한 worker1 Pod가 트래픽 후보로 남은 것이다.

## 9. Remediation

`12:12:10 KST`에 정확히 같은 worker1 VM을 다시 시작했다. Pod 삭제, Node 삭제, 강제 rollout 같은 추가 변경은 하지 않았다. 이는 VM·network·kubelet·containerd가 정상 복귀하는 기본 복구 흐름을 관찰하기 위한 선택이다.

## 10. Recovery

| 시각(KST) | 복구 관측 |
|---|---|
| 12:12:33 | Zabbix ICMP Problem Resolved |
| 12:12:51 | SSH 가능, zabbix-agent2/containerd/kubelet active, Node 3/3 Ready, replica 2/2 |
| 12:13:16 | Alertmanager active alert 0건 |
| 12:13:20 | Zabbix Agent unavailable Problem Resolved |
| 12:22:27 | 복구 시 발생한 Pod restart 10분 관측창 경보까지 최종 해제 |

worker1의 애플리케이션 Pod는 새 IP `10.244.1.26`으로 다시 Ready가 되었고 EndpointSlice에 재등록됐다.

## 11. Verification

복구 후 Ingress 기준선은 `200/200` 성공, 평균 `14.572 ms`, p95 `17.048 ms`, 최대 `37.913 ms`였다. worker2가 113건, worker1이 87건을 처리해 두 replica 모두 실제 트래픽에 복귀했음을 확인했다.

복구 직후 한 차례 증가한 container restart 때문에 `ApplicationPodRestarting` 경보가 10분 관측창 동안 나타났고 `12:22:27`에 해제됐다. 최종 종료 조건은 세 Node Ready, replica 2/2, 두 Endpoint Ready, Linux 핵심 서비스 active, Zabbix Problem Resolved, Alertmanager active 0건, HTTP 재시험 성공을 모두 충족했다.

## 12. Lessons Learned

- healthy replica가 다른 Worker에 이미 실행 중이어야 초기 장애 구간의 용량을 유지할 수 있다.
- hard node failure에서는 readiness probe만으로 즉시 Endpoint를 제거할 수 없고 Node 상태 감지 시간이 서비스 영향에 포함된다.
- “Kubernetes가 자동 failover한다”는 설명보다 요청별 실패·latency와 Endpoint 변화를 함께 제시해야 한다.
- 단일 Ingress Controller가 worker2에 있어 이번 worker1 시험은 관측 가능했지만, worker2 장애까지 견디는 Ingress HA는 아니다.
- 더 엄격한 가용성이 필요하면 다중 Ingress replica·독립 장애 도메인·외부 load balancer와 failover 탐지 설정을 별도 설계하고 다시 측정해야 한다.
