# Prometheus Kubernetes 모니터링

기록일: 2026-09-29
현재 범위: Kubernetes 상태, kubelet 리소스 지표, Spring Boot 애플리케이션 지표 수집

## 역할 분리

```text
Zabbix
→ Ubuntu VM, CPU, 메모리, 디스크, 네트워크, systemd 서비스

Prometheus
→ Kubernetes Node/Pod/Replica 상태, Pod 리소스, 애플리케이션 HTTP 지표
```

Zabbix와 같은 Linux 지표를 중복 수집하기 위해 node-exporter를 추가하지 않는다. kubelet의 `/metrics`, `/metrics/cadvisor`, `/metrics/resource`와 Kubernetes 객체 상태를 사용한다.

## 구성 요소

| 구성 요소 | 버전 | 역할 |
|---|---|---|
| Prometheus | `v3.14.0` | 지표 수집, 저장, PromQL 조회 |
| kube-state-metrics | `v2.20.0` | Kubernetes 객체의 원하는 상태와 현재 상태를 지표로 변환 |
| Spring Boot Actuator | 애플리케이션 포함 | 요청 수, 오류, 지연시간, JVM 지표 노출 |

두 컨테이너 이미지 모두 Registry manifest에서 `linux/arm64` 지원을 확인했다. `latest` 대신 tag와 multi-architecture digest를 함께 고정했다.

현재 kube-state-metrics `v2.20.0`의 client-go 기준은 Kubernetes `v1.36`이고 실습 클러스터는 `v1.37.0`이다. 최신 릴리스 간 한 단계 차이이므로 호환된다고 가정하지 않고, 배포 후 Node·Pod·Deployment metric이 실제로 생성되는지를 완료 조건으로 사용한다.

## Helm을 사용하지 않은 이유

현재 단계에서는 ServiceAccount, RBAC, ConfigMap, Deployment, Service와 scrape 대상이 어떻게 연결되는지 이해하는 것이 먼저다. 전체 monitoring stack을 Helm으로 한 번에 설치하면 이러한 관계가 가려지므로 Kubernetes 기본 리소스와 Kustomize로 구성했다. Grafana와 Alertmanager는 Prometheus 수집 검증 후 별도 단계에서 추가한다.

## 수집 경로

```text
Prometheus
├── Kubernetes API Server /metrics
├── kubelet /metrics
├── kubelet /metrics/cadvisor
├── kubelet /metrics/resource
├── kube-state-metrics :8080
└── monitoring-app Pods /actuator/prometheus
```

Prometheus가 kubelet 포트에 직접 연결하지 않고 Kubernetes API Server의 Node proxy를 사용한다. ServiceAccount token과 클러스터 CA로 API Server에 인증하며, 필요한 읽기 권한만 ClusterRole에 부여한다.

애플리케이션은 Service VIP 하나가 아니라 Ready 상태인 각 Pod를 직접 발견해 수집한다. 따라서 metric에 `pod`, `node`, `namespace` label이 붙고 Replica별 상태를 구분할 수 있다.

## 리소스와 보존 정책

| Workload | CPU request / limit | Memory request / limit |
|---|---:|---:|
| Prometheus | `200m / 1` | `384Mi / 1Gi` |
| kube-state-metrics | `50m / 200m` | `64Mi / 256Mi` |

Prometheus 보존 기간은 3일, 최대 TSDB 크기는 2GB로 제한했다. 초기 학습 단계에서는 `emptyDir`를 사용하므로 Prometheus Pod가 재생성되면 과거 metric이 사라진다. 수집과 질의가 검증된 뒤 영구 스토리지 필요성을 별도로 결정한다.

## 배포 파일

```text
monitoring/prometheus/
├── namespace.yaml
├── rbac.yaml
├── kube-state-metrics.yaml
├── prometheus.yaml
├── prometheus.yml
└── kustomization.yaml
```

적용 명령:

```bash
kubectl apply -k monitoring/prometheus
```

Prometheus는 NodePort `30090`으로 공개한다.

```text
http://192.168.64.8:30090
```

## 필수 검증 Query

```promql
up
```

```promql
kube_node_status_condition{condition="Ready",status="true"}
```

```promql
kube_pod_status_phase{namespace="application",phase="Running"}
```

```promql
kube_deployment_spec_replicas{namespace="application",deployment="monitoring-app"}
```

```promql
kube_deployment_status_replicas_available{namespace="application",deployment="monitoring-app"}
```

```promql
sum by (pod) (rate(container_cpu_usage_seconds_total{namespace="application",container="monitoring-app"}[5m]))
```

```promql
sum by (pod) (container_memory_working_set_bytes{namespace="application",container="monitoring-app"})
```

```promql
sum(rate(http_server_requests_seconds_count{job="monitoring-app"}[5m]))
```

```promql
sum(rate(http_server_requests_seconds_count{job="monitoring-app",status=~"5.."}[5m]))
/
sum(rate(http_server_requests_seconds_count{job="monitoring-app"}[5m]))
```

```promql
histogram_quantile(
  0.95,
  sum by (le) (rate(http_server_requests_seconds_bucket{job="monitoring-app"}[5m]))
)
```

## 완료 기준

- Prometheus와 kube-state-metrics Pod가 Ready
- Prometheus Targets가 모두 UP
- 세 Node의 Ready metric 존재
- 애플리케이션 Deployment의 desired/available replica가 각각 2
- 각 애플리케이션 Pod의 CPU·메모리 metric 존재
- `/api/test`, `/api/error`, `/api/slow` 호출이 HTTP metric에 반영
- 구성과 실제 조회 결과 문서화

## 현재 상태

2026-09-29에 Server-side dry-run과 실제 배포를 완료했다. Prometheus와 kube-state-metrics가 Ready 상태가 됐으며, Targets API에서 다음 14개 수집 대상이 모두 `UP`인 것을 확인했다.

| Job | 대상 수 | 확인 내용 |
|---|---:|---|
| kube-state-metrics | 1 | Kubernetes 객체 상태 |
| kubernetes-apiservers | 1 | API Server 지표 |
| kubernetes-cadvisor | 3 | 노드별 컨테이너 지표 |
| kubernetes-kubelets | 3 | kubelet 지표 |
| kubernetes-resource | 3 | Pod 리소스 지표 |
| monitoring-app | 2 | 두 애플리케이션 Pod의 Actuator 지표 |
| prometheus | 1 | Prometheus 자체 상태 |

PromQL로 세 Node의 `Ready=1`, 애플리케이션 Pod 두 개의 `Running=1`, Deployment의 desired/available replica `2/2`, Pod별 CPU·메모리 지표를 확인했다. 이는 kube-state-metrics가 클러스터 `v1.37.0`에서 필요한 지표를 실제로 제공한다는 검증 결과이기도 하다.

### 최종 Target 화면 증거

![Prometheus target health](images/prometheus-targets.png)

최종 화면에서 7개 scrape pool이 모두 녹색으로 표시된다. `kube-state-metrics 1/1`, `kubernetes-apiserver 1/1`, 세 노드의 `cadvisor 3/3`, `kubelet 3/3`, `resource 3/3`, 두 애플리케이션 Pod `2/2`, Prometheus 자체 `1/1`로 합계 `14/14 UP`이다. 이 화면은 각 수집 경로가 활성 상태임을 보여주며, 개별 metric의 의미와 값은 PromQL 검증 결과로 별도 확인했다.

## HTTP 히스토그램 문제와 해결

처음 배포한 v2 애플리케이션에는 요청의 count, sum, max는 있었지만 `http_server_requests_seconds_bucket`이 없었다. `histogram_quantile()`은 bucket의 누적 분포를 이용하므로 bucket이 없으면 p95를 계산할 수 없다.

다음 설정을 추가한 v3 이미지를 빌드하고 배포했다.

```properties
management.metrics.distribution.percentiles-histogram.http.server.requests=true
management.metrics.distribution.slo.http.server.requests=100ms,250ms,500ms,1s,2s,5s
```

```text
Image:  docker.io/dltjddn0924/monitoring-app:v3
Digest: sha256:5855c772129678f8073d24ba59336b4d9ffc253eea011ee0c951ddfcee5ad2a8
Target: linux/arm64
```

배포 후 두 v3 Pod에서 bucket metric을 수집했다. 여러 scrape 주기에 걸쳐 정상·지연·오류 요청을 발생시킨 뒤 다음 결과를 얻었다.

| 지표 | 실제 결과 | 해석 |
|---|---:|---|
| `/api/version` p95 | 약 `0.0039s` | 정상 요청 지연시간 |
| `/api/slow` p95 | 약 `2.1401s` | 의도한 2초 지연을 탐지 |
| 최근 HTTP 5xx 비율 | 약 `0.0483` (4.83%) | 의도적으로 발생시킨 오류 반영 |

짧은 요청 묶음을 한 번만 보냈을 때 `/api/slow` p95가 `NaN`으로 표시됐다. 이는 설정 실패가 아니라 `rate(...[5m])`가 계산할 두 scrape 표본 사이에 counter 증가가 없었기 때문이다. 요청을 두 번 이상의 수집 주기에 걸쳐 발생시키자 실제 p95가 계산됐다.

## v2에서 v3 롤링 업데이트 검증

v3 배포 중 `/api/version`에 600회 연속 요청을 보냈다.

```text
Total Requests:      600
Successful Requests: 600
Failed Requests:     0
Success Rate:        100.00%
Average Latency:     6.540 ms
p95 Latency:         12.618 ms
Maximum Latency:     84.728 ms
```

응답은 v2 564건, v3 36건이었고 새 v3 Pod의 응답이 교체 구간에서 관측됐다. 테스트 종료 시점에는 일부 v2 Pod가 아직 응답했지만, rollout 완료 후 별도 20회 검사에서 v3 Pod 두 개가 각각 10회씩 처리했고 20/20 요청이 성공했다.

따라서 이번 측정 구간에서 `preStop: sleep 5`, readiness probe, `maxUnavailable: 0`이 적용된 실제 버전 업데이트는 요청 손실 없이 완료됐다. 단일 성공 실험이 모든 환경의 무중단을 보장하지는 않으므로 결과 범위를 해당 측정 구간으로 한정한다.

증거 파일: `docs/results/prometheus-histogram-v2-to-v3-2026-09-29.csv`

## kube-state-metrics probe 장애와 수정

Grafana 배포 검증 중 Node·Pod·Replica 쿼리가 빈 결과를 반환했다. Prometheus Target API에서는 kube-state-metrics가 `connection refused`, Kubernetes에서는 `CrashLoopBackOff`와 15회 재시작을 확인했다.

직전 컨테이너 로그에는 API Server 통신 성공, ARM64 실행, 8080/8081 listener 시작이 기록됐고 애플리케이션 오류는 없었다. 종료 상태도 `OOMKilled`가 아니라 `reason=Error`, `exitCode=2`였다. Pod Event에서 다음 직접 원인을 확인했다.

```text
Liveness probe failed: HTTP probe failed with statuscode: 404
Container kube-state-metrics failed liveness probe, will be restarted
```

잘못된 설정은 `/livez`를 telemetry port 8081로 호출한 것이었다. kube-state-metrics 공식 health endpoint 구분은 다음과 같다.

```text
main metrics port 8080: /healthz, /livez
self telemetry port 8081: /readyz
```

따라서 readiness는 `telemetry` port의 `/readyz`를 유지하고, liveness만 `metrics` port 8080의 `/livez`로 수정했다. 두 probe의 timeout은 공식 표준 manifest와 맞춰 5초로 명시했다.

이 장애는 kube-state-metrics 프로세스 자체가 실패한 것이 아니라 잘못된 probe가 정상 프로세스를 반복 종료시킨 구성 오류다. Kubernetes의 자동 재시작은 올바른 health 판정이 전제되어야 하며, 잘못된 liveness probe는 오히려 가용성을 해칠 수 있다는 운영상 교훈을 남긴다.

수정 배포 후 다음 복구를 확인했다.

```text
kube-state-metrics Prometheus Target: UP=1
Node Ready 합계:                    3
monitoring-app available replicas:  2
```

Node와 replica 값은 Grafana datasource proxy를 통해 조회했다. 따라서 exporter만 시작된 것이 아니라 `kube-state-metrics → Prometheus → Grafana` 전체 데이터 경로가 복구됐다.
