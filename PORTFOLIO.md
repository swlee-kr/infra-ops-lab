# 가상화 기반 고가용성 Kubernetes 인프라 운영 포트폴리오

## 1. 프로젝트 한 줄 소개

Apple Silicon MacBook에서 ARM64 Ubuntu VM 3대와 kubeadm Kubernetes를 직접 구성하고, VM·Kubernetes·애플리케이션의 장애를 서로 다른 관측 계층에서 탐지해 서비스 영향 측정부터 복구 검증까지 연결한 개인 인프라 운영 프로젝트다.

## 2. 수행 목적

단순 설치가 아니라 다음 질문에 답하는 것을 목표로 했다.

> 한 Worker 또는 Pod가 실패해도 서비스가 유지되는가? 운영자는 어떤 계층의 증거로 원인을 좁히고 복구 완료를 판단할 수 있는가?

```text
Build -> Deploy -> Monitor -> Detect -> Alert
-> Maintain Service -> Investigate -> Recover -> Verify -> Improve
```

## 3. 담당 범위

개인 프로젝트로 다음 전 과정을 수행했다.

- UTM 기반 Ubuntu Server ARM64 VM 3대 구성
- hostname, 고정 IP, routing, DNS, SSH 및 노드 간 통신 검증
- containerd와 kubeadm 기반 Control Plane 1대·Worker 2대 클러스터 구축
- Spring Boot 테스트 애플리케이션 image build 및 Kubernetes 배포
- replica 분산, readiness/liveness probe, RollingUpdate, PDB 설계
- Zabbix 기반 VM/Linux 모니터링
- Prometheus·kube-state-metrics 기반 Kubernetes/Application metric 수집
- Grafana dashboard와 Loki·Alloy 중앙 로그 조회
- Alertmanager 경보 수명주기 검증
- Bash·Python 기반 반복 점검, HTTP 가용성 측정, 사고 증거 수집과 보고서화
- GenAI가 관측 사실·가능한 원인·권장 확인을 구분하도록 분석 보조 경계 설계

## 4. 아키텍처

```text
MacBook ARM64
├── Docker Desktop
│   └── Zabbix Server / Web / PostgreSQL
└── UTM Shared Network
    ├── k8s-master  192.168.64.8
    │   ├── Kubernetes Control Plane
    │   ├── Prometheus
    │   ├── kube-state-metrics
    │   └── Alertmanager
    ├── k8s-worker1 192.168.64.9
    │   └── monitoring-app replica A
    └── k8s-worker2 192.168.64.10
        ├── monitoring-app replica B
        ├── Grafana
        ├── Loki
        └── Alloy

Client -> Ingress -> Service -> Ready Pod A/B
VM -> Zabbix Agent -> Zabbix Trigger
Kubernetes/App -> Prometheus -> Alertmanager
Pod logs/Events -> Alloy -> Loki -> Grafana
Evidence -> Python -> GenAI advisory analysis -> Report
```

고가용성 범위는 두 Worker에 분산된 애플리케이션의 서비스 연속성이다. 단일 Control Plane과 단일 모니터링 구성요소까지 HA라고 과장하지 않는다.

## 5. 핵심 설계 결정

### Docker와 containerd 역할 분리

Docker는 애플리케이션 image build와 Zabbix 컨테이너 운영에 사용하고, Kubernetes의 container runtime은 containerd를 사용했다. Image build 도구와 cluster runtime을 같은 기술로 설명하지 않았다.

### replica의 Worker 분산

`topologySpreadConstraints`로 애플리케이션 replica 두 개를 서로 다른 Worker에 배치했다. 한 Worker의 장애가 두 replica를 동시에 제거하지 않도록 하기 위한 설계다.

### readiness와 liveness 분리

- readinessProbe: 요청을 받을 준비가 된 Pod만 Service Endpoint에 포함
- livenessProbe: 응답 불능 컨테이너를 kubelet이 재시작

### 관측 도구의 책임 분리

| 도구 | 운영 질문 |
|---|---|
| Zabbix | VM과 Linux 서비스가 정상인가? |
| Prometheus | Kubernetes와 애플리케이션 상태가 정상인가? |
| Loki | 같은 시각에 어떤 로그와 Event가 있었는가? |
| Grafana | metric과 log의 시간 변화를 어떻게 빠르게 볼 것인가? |
| Alertmanager | 어떤 Prometheus 경보가 발생·해제됐는가? |

### GenAI 안전 경계

GenAI는 사고 데이터를 요약하고 확인 순서를 제안하지만 `kubectl delete`, 서비스 재시작, VM 재부팅 같은 변경 작업은 실행하지 않는다. 모델 장애나 잘못된 추론이 운영 변경으로 직접 이어지지 않도록 운영자 승인 경계를 유지했다.

## 6. 정량 검증 결과

| 실험 | 요청 결과 | 핵심 관찰 |
|---|---:|---|
| Pod failure 초기 | 1,799/1,800 | 실패 1건을 숨기지 않고 무중단으로 판정하지 않음 |
| Pod failure 통합 재시험 | 900/900 | 약 22초 내 새 Pod Ready, 신규 Pod가 240건 처리 |
| RollingUpdate 초기 | 1,798/1,800 | 초기 설정의 전환 실패 확인 |
| Rolling restart 개선 | 1,800/1,800 | preStop과 rollout 설정 개선 후 해당 구간 100% |
| v2 -> v3 RollingUpdate | 600/600 | 두 버전 전환 중 요청 성공 |
| Application latency | 190/190 | p95 약 2.017초, Prometheus Firing·Loki log 상관분석 |
| Latency 중 정상 endpoint | 20/20 | `/api/test` p95 11.143ms로 정상 서비스 유지 |
| Worker1 CPU overload | 2,100/2,100 | CPU 97.60~100%, Zabbix Problem/Resolved 확인 |
| CPU 복구 후 | 20/20 | p95 6.812ms, 시험 프로세스와 핵심 서비스 정상화 |
| Ingress 정상 기준선 | 200/200 | p95 18.748ms, 두 Pod가 103/97건 처리 |
| Worker1 VM failure | 2,385/2,400 | 성공률 99.38%, 전환 구간 timeout 15건, 무중단 아님 |
| Worker1 VM recovery | 200/200 | p95 17.048ms, 두 Pod 113/87건, 모든 경보 해제 |

CSV와 사고 context JSON은 [docs/results](docs/results)에 원본으로 보존했다.

## 7. 대표 문제 해결 경험

### kube-state-metrics CrashLoopBackOff

컨테이너 log만 보면 metric server와 telemetry server가 정상 시작됐지만 liveness probe는 HTTP 404를 반환했다. 애플리케이션 프로세스 자체가 아니라 probe path와 실제 endpoint의 불일치로 계층을 좁혔다. 올바른 health endpoint로 수정한 뒤 Pod Ready와 Prometheus target UP을 함께 확인했다.

### RollingUpdate 중 요청 실패

초기 시험에서 1,800건 중 2건이 실패했다. replica 수만 보고 무중단으로 주장하지 않고 요청별 timestamp와 응답 Pod를 CSV로 남겼다. `maxUnavailable: 0`, `maxSurge: 1`, readiness, preStop을 조정한 뒤 재시험에서 1,800/1,800을 측정했다.

### 짧은 Pod 장애와 alert fatigue

Pod 삭제 후 약 22초 만에 replica가 복구됐다. `ApplicationReplicasUnavailable`의 2분 지속 조건 때문에 경보가 Firing으로 전환되지 않았으며, 이를 탐지 실패가 아닌 일시 변동 억제 설계로 해석했다.

### Worker 장애 중 15건 timeout

두 replica가 서로 다른 Worker에 있어도 hard node failure 직후에는 Kubernetes가 heartbeat 유실을 판단하기 전까지 죽은 Pod의 Endpoint가 잠시 Ready로 남았다. 이 때문에 2,400건 중 15건이 timeout됐다. 실패를 삭제하거나 무중단으로 포장하지 않고 HTTP timestamp, Node `Unknown`, Endpoint `ready=false`, Prometheus·Zabbix 발생 시각을 맞춰 원인을 확인했다. 장애 감지 이후 worker2가 요청을 계속했고, 복구 후 두 Pod가 다시 트래픽을 처리하는 것까지 검증했다.

## 8. 사고 대응 방식

모든 사고는 다음 12단계로 기록한다.

```text
Normal State -> Failure Injection -> Detection -> Alert
-> Service Impact -> Investigation -> Evidence -> Root Cause
-> Remediation -> Recovery -> Verification -> Lessons Learned
```

- [CPU 과부하](docs/incidents/cpu-overload.md)
- [Pod 장애](docs/incidents/pod-failure.md)
- [애플리케이션 지연](docs/incidents/high-latency.md)
- [Worker VM 장애](docs/incidents/worker-failure.md)

## 9. 현재 검증 상태

| 항목 | 상태 |
|---|---|
| VM·Linux·Network | 완료 |
| kubeadm Kubernetes | 완료 |
| Application HA·RollingUpdate | 완료 |
| Zabbix·Prometheus·Grafana·Loki·Alertmanager | 완료 |
| CPU·Pod·Latency·Worker 사고 시나리오 | 4/4 완료 |
| Worker VM 장애 통합 시나리오 | 완료, 99.38% 성공과 복구 검증 |
| Ingress 외부 경로 | Controller·rule·두 Pod 분산·장애 경로 검증 완료 |
| GenAI | Dry-run 완료, 실제 유료 API 호출은 범위 밖 |

필수 사고 시나리오는 4/4 완료했지만 전체 무중단이라고 표현하지 않는다. Worker VM 장애 시험에서 15건의 timeout이 실제로 측정됐으며, 단일 Control Plane·단일 Ingress Controller·단일 모니터링 구성요소는 고가용성 범위가 아니다.

## 10. 배운 점

- replica 개수보다 서로 다른 장애 도메인에 배치되는지가 중요하다.
- VM Running, Node Ready, Pod Ready, Service 정상은 서로 다른 복구 단계다.
- 화면의 초록색 상태보다 요청별 HTTP status와 latency가 가용성의 직접 증거다.
- metric은 이상 시점을 보여 주고 log와 Event는 원인 조사 맥락을 제공한다.
- 경보는 순간 spike보다 지속 시간과 운영자 행동 기준을 포함해야 한다.
- 자동화와 GenAI는 운영자의 판단을 보조해야 하며 파괴적 복구 권한을 가져서는 안 된다.
- Kubernetes의 hard node failure 감지는 즉시가 아니며, 감지 전 stale Endpoint가 서비스 영향으로 이어질 수 있다.

## 11. 면접용 30초 설명

“Apple Silicon MacBook의 UTM에 Ubuntu ARM64 서버 세 대를 구성하고 kubeadm으로 Kubernetes를 구축했습니다. 애플리케이션 replica를 두 Worker에 분산하고 Ingress·Service·readiness를 연결했습니다. Zabbix는 VM과 Linux, Prometheus는 Kubernetes와 애플리케이션, Loki는 로그를 담당하도록 분리했습니다. CPU·Pod·지연·Worker VM 장애 네 가지를 주입했고, Worker 장애에서는 2,400건 중 15건의 timeout도 숨기지 않고 Node 감지와 Endpoint 변경 지연으로 원인을 좁혔습니다. 복구 후 두 replica의 트래픽 복귀와 경보 해제까지 검증했으며 GenAI는 증거 분석만 수행하도록 권한을 제한했습니다.”

## 12. 상세 자료

- [README](README.md)
- [Architecture](docs/architecture.md)
- [Setup](docs/setup.md)
- [Ingress](docs/ingress.md)
- [Monitoring](docs/monitoring.md)
- [Incident runbook](docs/runbook.md)
- [Linux resource labs](docs/linux-resource-labs.md)
