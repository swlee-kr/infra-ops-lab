# Incident Experiment Runbook

이 문서는 장애 실험을 안전하고 재현 가능하게 실행하기 위한 순서다. 모든 시험은 Control Plane이 아니라 지정된 Worker 또는 애플리케이션 Pod만 대상으로 한다.

## 공통 사전 조건

```bash
./scripts/check-nodes.sh
```

정상 조건:

- Node 3/3 Ready
- application replica 2/2 Ready, worker1/worker2 분산
- Prometheus target 14개 이상 UP
- Alertmanager 활성 경보 없음
- Zabbix 세 Host Available
- Loki에서 application 로그 조회 가능

Mac에서 별도 터미널로 서비스 측정을 시작한다.

```bash
SCENARIO=<scenario-name> REQUESTS=3600 INTERVAL=0.2 ./scripts/traffic-test.sh
```

## Scenario 1 — CPU Overload

상태: `2026-11-24 통합 실험 완료`
증거: [`incidents/cpu-overload.md`](incidents/cpu-overload.md)

대상: `k8s-worker1` VM

목적: Linux CPU 부하가 Zabbix의 90%·5분 지속 조건을 거쳐 WARNING으로 감지되고 부하 종료 후 복구되는지 검증한다.

영향: worker1의 CPU 응답성이 낮아질 수 있다. worker2 replica가 서비스를 계속 처리해야 한다. Master에는 실행하지 않는다.

```bash
ssh k8sadmin@192.168.64.9
cd ~/infra-ops-lab
./scripts/cpu-stress.sh 360 2
```

스크립트는 `stress-ng`가 있으면 사용하고, 없으면 Linux 기본 `yes` 프로세스를 지정한 CPU worker 수만큼 실행한다. 두 방식 모두 지정 시간이 지나면 자동 종료한다.

예상 결과:

- `top`에서 stress-ng가 CPU를 사용
- 5분 지속 후 Zabbix High CPU Problem
- HTTP 측정은 worker2를 포함해 계속 진행
- 360초 후 부하 자동 종료
- CPU 정상화 후 Zabbix Resolved

복구: 스크립트가 자동 종료한다. 즉시 중단은 `Ctrl+C`, 남은 프로세스는 `pgrep -a stress-ng`로 먼저 확인한다.

## Scenario 2 — Pod Failure

상태: `2026-11-23 통합 재시험 완료`
증거: [`incidents/pod-failure.md`](incidents/pod-failure.md)

대상: worker1에 배치된 `monitoring-app` Pod 한 개

목적: Deployment 자가 복구, replica 저하 경보, 서비스 연속성을 함께 검증한다.

영향: 지정한 Pod 하나가 즉시 종료된다. 다른 Worker의 Pod는 유지된다. Deployment가 새 Pod를 만든다.

먼저 대상 이름과 Node를 확인한다.

```bash
kubectl get pods -n application -o wide
```

실제 worker1 Pod 이름을 아래에 넣는다.

```bash
kubectl delete pod <WORKER1_POD_NAME> -n application
```

예상 결과:

- ReplicaSet이 대체 Pod 생성
- 새 Pod readiness 전에는 Service Endpoint에서 제외
- `ApplicationReplicasUnavailable`이 2분 지속 시 Firing
- 복구가 2분보다 빠르면 Pending만 보이고 Firing 상태까지 진행되지 않을 수 있음
- 서비스 영향은 CSV로 판단

복구: 일반적으로 수동 작업이 필요 없다. 대체 Pod가 Ready가 되지 않으면 `describe`, Event, 현재·직전 로그로 원인을 조사한다.

## Scenario 3 — Application Latency

상태: `2026-11-24 통합 실험 완료`
증거: [`incidents/high-latency.md`](incidents/high-latency.md)

대상: 애플리케이션 `/api/slow`

목적: 5분 동안 p95 1초 초과가 지속될 때 Prometheus 경보, Alertmanager, Grafana, Loki가 같은 시간대를 가리키는지 검증한다.

영향: `/api/slow` 요청만 의도적으로 약 2초 지연된다. `/api/test` 서비스는 정상 기준선으로 별도 측정한다.

```bash
end=$((SECONDS + 390))
while (( SECONDS < end )); do
  curl -sS --max-time 5 http://192.168.64.8:30080/api/slow >/dev/null
done
```

예상 결과:

- Grafana `/api/slow` p95 약 2초
- 5분 지속 후 `ApplicationHighP95Latency` Firing
- Alertmanager Web UI·API에서 active 경보 확인
- Loki에서 같은 시각 slow 관련 애플리케이션 로그 확인

복구: 요청 루프가 끝나면 인위적 지연 트래픽이 사라진다. 5분 rate window와 경보 평가 주기 뒤 Alertmanager active 목록에서 사라지는지 확인한다.

## Scenario 4 — Worker VM Failure

상태: `2026-12-01 통합 실험·복구 검증 완료`
증거: [`incidents/worker-failure.md`](incidents/worker-failure.md)

대상: **`k8s-worker1`만** (`192.168.64.9`)

목적: VM 장애가 Zabbix Host Down과 Kubernetes Node NotReady로 각각 관측되며 worker2 replica가 서비스를 유지하는지 측정한다.

영향:

- worker1의 application Pod와 Zabbix Agent가 응답하지 않음
- 2분 후 Kubernetes NotReady/Replica 경보 가능
- 3분 후 Zabbix ICMP Host Unavailable 경보 가능
- worker2 단일 replica가 서비스 처리

UTM에서 VM 이름과 IP를 다시 확인한 뒤 **worker1만 정상 종료 또는 Stop**한다. Master와 worker2를 선택하면 안 된다.

예상 결과:

- Zabbix: ICMP/Agent unavailable Problem
- Kubernetes: worker1 NotReady, available replica 1/2
- Prometheus/Alertmanager: NodeNotReady와 ReplicaUnavailable
- Alertmanager: FIRING 상태 수신
- HTTP: worker2 응답 지속 여부를 CSV로 측정

복구 방법: UTM에서 `k8s-worker1`을 다시 시작한다. VM이 켜진 사실만으로 복구를 선언하지 않는다.

```bash
ssh k8sadmin@192.168.64.9
systemctl is-active zabbix-agent2 containerd kubelet
```

Master에서 확인한다.

```bash
./scripts/recovery-check.sh
```

최종 완료 조건:

- VM SSH 가능
- Zabbix Host Available
- containerd/kubelet active
- Node Ready
- application replica 2/2, 두 Worker 분산
- 복구 후 HTTP 성공
- Prometheus·Alertmanager 경보 해제
- Alertmanager active 목록에서 경보 해제

실측 결과는 `2,385/2,400` 성공(`99.38%`)이었다. VM 중단 후 Kubernetes가 Node 상태를 `Unknown`으로 바꾸기 전까지 worker1 Endpoint가 잠시 Ready로 남아 15건이 타임아웃됐다. 따라서 이 시험은 무중단으로 판정하지 않으며, 동일 시험의 재현 시에도 실제 CSV로 영향 범위를 다시 측정한다.

## 증거 수집

장애 중과 복구 후 각각 실행한다.

```bash
python3 automation/incident_collector.py \
  --scenario <scenario-name> \
  --affected-host <host-or-pod> \
  --loki-url http://192.168.64.8:30100
```

스크린샷만으로 결론 내리지 않는다. CSV, JSON, Event, PromQL, Trigger 발생·복구 시각을 함께 보존한다.
