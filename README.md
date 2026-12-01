# 가상화 기반 고가용성 Kubernetes 인프라 운영 프로젝트

> Highly Available Kubernetes Infrastructure Monitoring & GenAI-Assisted Incident Response System

가상화 기반 고가용성 Kubernetes 인프라를 직접 구축하고, Linux·Kubernetes·애플리케이션을 서로 다른 관측 계층에서 탐지한 뒤 서비스 영향 측정, 조사, 복구, 검증, GenAI 보조 분석까지 연결하는 인프라 운영 포트폴리오다.

면접·제출용 요약: [PORTFOLIO.md](PORTFOLIO.md)

> 이 프로젝트의 고가용성 범위는 **두 Worker에 분산된 애플리케이션 서비스 연속성**이다. 단일 Control Plane이나 단일 Prometheus 자체가 HA라는 뜻은 아니다.

## Portfolio Summary

| 구분 | 내용 |
|---|---|
| 유형 | 개인 인프라 구축·운영 포트폴리오 |
| 환경 | Apple Silicon MacBook, UTM, Ubuntu Server ARM64 VM 3대 |
| 핵심 문제 | Worker 또는 Pod 장애 중에도 서비스를 유지하고, 여러 관측 계층의 증거로 원인과 복구를 설명할 수 있는가? |
| 구현 범위 | Linux·Network → kubeadm Kubernetes → Application HA → Metrics·Logs·Alert → Incident Automation → GenAI 보조 분석 |
| 검증 방식 | 실제 장애 주입, 연속 HTTP 측정, Kubernetes Event, Zabbix Event, Prometheus query, Loki log, CSV·JSON 증거 |

### 핵심 성과

- 애플리케이션 replica 2개를 서로 다른 Worker에 분산하고 readiness/liveness probe, topology spread, PDB를 적용했다.
- RollingUpdate 개선 후 `1,800/1,800`, v2→v3 배포에서 `600/600` 요청 성공을 측정했다.
- worker1 CPU를 97.60~100%로 5분 이상 유지해 Zabbix Problem/Resolved를 재현하면서 HTTP `2,100/2,100` 성공을 확인했다.
- `/api/slow` p95 약 2.017초를 Prometheus가 Pending/Firing으로 감지하고, Alertmanager·Grafana·Loki를 같은 시간축에서 연계했다.
- Worker1 VM 중단 시험에서 Zabbix Host 문제와 Kubernetes NodeNotReady·Replica 경보를 함께 관측하고 복구까지 검증했다. Ingress 연속 요청은 `2,385/2,400(99.38%)`으로, 15건의 timeout을 숨기지 않고 원인을 분석했다.
- 장애 데이터를 Python으로 정규화하고 GenAI가 `관측 사실 / 가능한 원인 / 권장 확인`을 분리하도록 구현했다.
- GenAI에는 인프라 변경 권한을 주지 않아 분석과 실제 복구 실행의 책임을 분리했다.

### 설계에서 중요하게 본 것

- **도구 수보다 책임 분리:** Zabbix는 VM/Linux, Prometheus는 Kubernetes/Application, Loki는 로그, Grafana는 시각화를 담당한다.
- **화면보다 측정:** 브라우저 화면만 보고 가용성을 주장하지 않고 요청별 status·latency를 CSV로 기록한다.
- **발생보다 복구:** Problem 탐지만이 아니라 Resolved, Node Ready, replica 복구, HTTP 재시험까지 완료해야 사고를 종료한다.
- **한계 공개:** 단일 Control Plane과 단일 모니터링 구성요소를 전체 HA로 과장하지 않는다.

## Architecture

```text
MacBook ARM64
├── Docker Desktop: Zabbix Server / Web / PostgreSQL
└── UTM
    ├── k8s-master  (192.168.64.8): Control Plane + core alerting
    ├── k8s-worker1 (192.168.64.9): monitoring-app replica A
    └── k8s-worker2 (192.168.64.10): monitoring-app replica B + Grafana/Loki

Client -> Ingress Controller -> Kubernetes Service -> Ready Pod A/B
VM -> Zabbix -> Trigger -> Notification
Kubernetes/App -> Prometheus -> Alertmanager Web UI/API
Pod logs/Events -> Alloy -> Loki -> Grafana
Incident evidence -> Python -> GenAI advisory analysis -> Report
```

상세 설계와 한계: [docs/architecture.md](docs/architecture.md)

### Unified Monitoring Dashboard

![Grafana Infra Ops Lab overview](docs/images/grafana-overview.png)

Grafana 한 화면에서 Kubernetes Node `3/3`, 애플리케이션 Pod `2`, Deployment replica `2/2`, Pod별 CPU·메모리와 HTTP request rate·5xx·p95 latency를 확인한다. 이 화면은 운영 상태를 빠르게 파악하기 위한 시각화이며, 장애 영향과 가용성 수치는 `docs/results`의 CSV·JSON 원본으로 별도 검증한다.

### Linux VM Monitoring

![Zabbix Kubernetes hosts](docs/images/zabbix-kubernetes-hosts.png)

Zabbix는 Control Plane과 Worker 2대의 Agent interface를 감시한다. 캡처 시점에 세 호스트 모두 `Enabled`, Agent availability `ZBX` 녹색이며 각 호스트의 Linux Item 96개가 수집되고 있다.

### Prometheus Scrape Health

![Prometheus target health](docs/images/prometheus-targets.png)

Prometheus는 kube-state-metrics, API Server, 세 노드의 cAdvisor·kubelet·resource metrics, 애플리케이션 Pod 2개와 Prometheus 자체를 수집한다. 캡처 시점의 7개 scrape pool은 합계 `14/14 UP`이다.

## Technology Responsibilities

| Tool | 책임 | 대표 질문 |
|---|---|---|
| Zabbix | VM·Linux 인프라 | 서버와 systemd 서비스가 정상인가? |
| Prometheus | Kubernetes·애플리케이션 metric | Node·Pod·복제본·HTTP가 정상인가? |
| Grafana | 통합 시각화 | 전체 상태가 어떻게 변했는가? |
| Loki + Alloy | 중앙 로그와 Event | 같은 시각에 무슨 일이 있었는가? |
| Alertmanager | Prometheus 경보 전달 | 어떤 경보를 언제 묶어 보낼 것인가? |
| Python | 가용성 측정·증거 수집·보고서 | 장애 영향과 복구를 재현 가능하게 증명했는가? |
| GenAI | 관측 사실 기반 분석 보조 | 가능한 원인과 다음 확인 항목은 무엇인가? |

## Current Status

상태 기준일: 2026-12-01

| 영역 | 상태 | 검증 근거 |
|---|---|---|
| Ubuntu VM·Network·SSH | 완료 | 세 VM 고유 ID, 고정 주소, 상호 통신, DNS |
| Kubernetes kubeadm cluster | 완료 | Master + Worker 2대, Node 3/3 Ready |
| Application HA | 완료 | 2 replicas, topology spread, probes, PDB |
| Ingress 외부 경로 | 완료 | F5 NGINX Ingress Controller 5.8.1, 200/200, 두 Pod 103/97 |
| RollingUpdate | 완료 | 개선 후 1,800/1,800, v2→v3 600/600 성공 |
| Zabbix | 완료 | 세 Host 수집, Linux·kubelet·containerd·ICMP Trigger |
| Prometheus | 완료 | 14 targets UP, Node/Pod/Replica/App metrics |
| Grafana | 완료 | Node 3, Pods 2, Replica 2/2, HTTP panels |
| Alertmanager 내부 경로 | 완료 | rule 6개 health ok, 합성 alert active→resolved |
| 외부 알림 | 범위 제외 | 사용자가 선택하지 않음; Alertmanager Web UI·API로 로컬 검증 |
| Loki + Alloy | 완료 | ARM64 배포, Pod logs·Events 라벨, 실제 `/api/slow` WARN 조회 |
| 자동화 | 구현·로컬 검증 완료 | HTTP 측정, 상태 확인, 증거 수집, 보고서 생성 |
| 실제 4개 사고 시나리오 | 4/4 완료 | CPU·Latency·Pod·Worker VM 장애와 복구 증거 보존 |
| GenAI | Dry-run 완료 | Responses API Structured Outputs, 실제 API 호출 대기 |

프로젝트의 구축·배포·관측·장애 주입·조사·복구·검증 범위를 완료했다. 외부 메시지 전송은 사용자의 범위 결정에 따라 제외하고 Alertmanager Web UI/API와 Zabbix Problem/Resolved로 경보 수명주기를 검증했다. GenAI는 안전 경계를 확인하는 dry-run 범위이며 실제 복구 권한이 없다.

## Verified Results

| Experiment | Requests | Success | Result |
|---|---:|---:|---|
| Pod failure (초기) | 1,800 | 1,799 (99.94%) | 실패 1건을 숨기지 않고 기록 |
| Pod failure (통합 재시험) | 900 | 900 (100%) | 약 22초 내 자가 복구, 신규 Pod가 240건 처리 |
| RollingUpdate v1→v2 (초기) | 1,800 | 1,798 (99.89%) | 무중단으로 판정하지 않음 |
| Rolling restart + preStop | 1,800 | 1,800 (100%) | 해당 측정 구간 무중단 |
| RollingUpdate v2→v3 | 600 | 600 (100%) | 해당 측정 구간 무중단 |
| kubelet down on worker1 | 100 | 100 (100%) | 다른 replica가 서비스 유지 |
| kubelet recovered | 100 | 100 (100%) | 두 Pod 트래픽 처리 복구 |
| 2026-11-23 baseline smoke | 20 | 20 (100%) | 두 v3 Pod 각각 10회 처리 |
| 전체 VM 재시작 후 복구 | 20 | 20 (100%) | Node 3/3, Pod 정상, 두 replica 응답 |
| Application latency `/api/slow` | 190 | 190 (100%) | p95 2.017초, Prometheus Firing, Alertmanager·Loki 연계 |
| Latency 중 정상 `/api/test` | 20 | 20 (100%) | p95 11.143ms, 정상 endpoint 서비스 유지 |
| Latency 복구 후 `/api/test` | 20 | 20 (100%) | p95 9.050ms, Prometheus·Alertmanager 경보 해제 |
| Worker1 CPU overload | 2,100 | 2,100 (100%) | Zabbix 97.60~100%, Problem/Resolved, p95 11.533ms |
| CPU 복구 후 `/api/test` | 20 | 20 (100%) | p95 6.812ms, 시험 프로세스 정리·핵심 서비스 active |
| Ingress 정상 기준선 | 200 | 200 (100%) | p95 18.748ms, 두 Pod 103/97 처리 |
| Worker1 VM failure | 2,400 | 2,385 (99.38%) | Node 감지 전환 중 timeout 15건, 무중단 아님 |
| Worker1 VM recovery | 200 | 200 (100%) | p95 17.048ms, 두 Pod 113/87 처리, 경보 해제 |

원본 CSV는 [docs/results](docs/results)에 보존한다. 단일 성공 시험을 모든 환경의 무중단 보장으로 확대 해석하지 않는다.

지연 장애의 12단계 실험 기록: [docs/incidents/high-latency.md](docs/incidents/high-latency.md)

CPU 과부하의 12단계 실험 기록: [docs/incidents/cpu-overload.md](docs/incidents/cpu-overload.md)

Pod 장애의 초기 실패와 개선 후 재검증 기록: [docs/incidents/pod-failure.md](docs/incidents/pod-failure.md)

Worker VM 장애의 다계층 탐지와 복구 기록: [docs/incidents/worker-failure.md](docs/incidents/worker-failure.md)

## Quick Health Check

Mac에서 외부 진입점을 확인한다.

```bash
./scripts/health-check.sh
```

Master에서 Kubernetes 내부 상태를 확인한다.

```bash
./scripts/check-nodes.sh
```

HTTP 가용성과 지연시간을 CSV로 저장한다.

```bash
HOST_HEADER=app.infra-ops.local \
SCENARIO=normal REQUESTS=600 \
./scripts/traffic-test.sh http://192.168.64.8:30081/api/test
```

## Incident Workflow

1. 정상 기준선과 HTTP 측정을 시작한다.
2. [docs/runbook.md](docs/runbook.md)의 대상·영향·복구 명령을 확인한다.
3. 통제된 장애를 주입한다.
4. Zabbix Problem과 Prometheus Pending/Firing을 Alertmanager Web UI·API에서 확인한다.
5. Grafana에서 metric 시간 범위를 고정하고 Loki 로그·Event를 조회한다.
6. 읽기 전용 사고 증거를 수집한다.
7. 운영자가 원인을 판단하고 복구한다.
8. Node Ready, replica 2/2, HTTP, Alertmanager 경보 해제를 함께 확인한다.
9. 12단계 보고서를 보완한다.

```bash
python3 automation/incident_collector.py \
  --scenario worker-failure \
  --affected-host k8s-worker1 \
  --loki-url http://192.168.64.8:30100

python3 automation/incident_report.py \
  docs/results/incident-context-worker-failure-YYYYMMDD-HHMMSS.json
```

GenAI는 선택 사항이며 자동 복구 권한이 없다. 사용법: [docs/genai.md](docs/genai.md)

## Repository Layout

```text
app/          Spring Boot test application and Dockerfile
kubernetes/   application Deployment, Service, Ingress, PDB
monitoring/   Zabbix, Prometheus, Grafana, Alertmanager, Loki/Alloy
scripts/      repeatable operational checks and controlled load
automation/   HTTP measurement, incident collection, GenAI, reporting
docs/         architecture, setup, monitoring, alerts, incidents, evidence
```

## Reproduce

전제 조건은 ARM64 Ubuntu VM 3대, kubeadm cluster, `kubectl`이 설정된 Control Plane이다. 실제 주소와 자원 배치는 [구축 문서](docs/setup.md)를 따른다.

애플리케이션과 Kubernetes 모니터링 구성은 Kustomize로 렌더링·배포한다.

```bash
kubectl apply -k kubernetes/ingress-controller
kubectl apply -k kubernetes
kubectl apply -k monitoring/prometheus
kubectl apply -k monitoring/grafana
kubectl apply -k monitoring/alertmanager
kubectl apply -k monitoring/loki
```

Zabbix는 Mac Docker Desktop에서 별도 운영한다. 실제 비밀번호가 들어간 `.env`는 저장소에 포함하지 않는다.

```bash
cp monitoring/zabbix/.env.example monitoring/zabbix/.env
# monitoring/zabbix/.env의 비밀번호를 로컬에서 설정
docker compose --env-file monitoring/zabbix/.env \
  -f monitoring/zabbix/compose.yaml up -d
```

배포 후에는 실행 여부만 보지 않고 외부 진입점과 Kubernetes 내부 상태를 모두 확인한다.

```bash
./scripts/health-check.sh
./scripts/check-nodes.sh
```

> 이 저장소만으로 UTM VM과 kubeadm cluster가 자동 생성되지는 않는다. 초기 Linux·Network·kubeadm 구성은 학습과 검증을 위해 수동으로 구축하고 [docs/setup.md](docs/setup.md)에 기록했다.

## Engineering Decisions and Limits

- Kubernetes runtime은 `containerd`, 애플리케이션 image build는 Docker로 역할을 분리했다.
- ARM64 manifest가 있는 image만 사용하고 실제 digest와 architecture를 확인했다.
- Helm보다 Kubernetes resource를 먼저 이해하기 위해 핵심 구성은 YAML·Kustomize로 관리했다.
- 외부 메시지 알림은 사용자 범위 결정에 따라 제외하고 Alertmanager Web UI/API에서 경보 수명주기를 검증했다.
- 단일 Control Plane, 단일 Prometheus·Grafana·Loki 구성은 모니터링 자체의 고가용성을 제공하지 않는다.
- 단일 Ingress Controller를 worker2에 배치했으므로 이번 worker1 장애 경로는 검증했지만 Ingress 계층 자체는 HA가 아니다.
- 운영 자동화는 읽기·측정·보고서 생성에 집중하고 GenAI와 자동화 코드에 파괴적 복구 권한을 주지 않았다.

## Documentation

- [VM·Kubernetes 구축](docs/setup.md)
- [Architecture](docs/architecture.md)
- [Zabbix monitoring](docs/monitoring.md)
- [Zabbix alerts](docs/alerts.md)
- [Prometheus](docs/prometheus.md)
- [Grafana](docs/grafana.md)
- [Alertmanager](docs/alertmanager.md)
- [Loki + Alloy](docs/loki.md)
- [RollingUpdate](docs/rolling-update.md)
- [Ingress and traffic routing](docs/ingress.md)
- [Linux CPU·Memory·Disk 실습](docs/linux-resource-labs.md)
- [Incident Runbook](docs/runbook.md)
- [GenAI boundary](docs/genai.md)

## Secret Policy

다음 값은 저장소에 기록하지 않는다.

- Grafana·Zabbix 비밀번호
- OpenAI API key
- Kubernetes token·certificate

`.env`는 Git 제외 대상이며 저장소에는 값이 없는 `.env.example`만 둔다. API key와 비밀번호를 채팅이나 화면 캡처에 남기지 않는다.
