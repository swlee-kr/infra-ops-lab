# Loki 중앙 로그 구성

## 목적

Prometheus와 Zabbix가 이상을 알려주면 Loki에서 같은 시각의 Pod 로그와 Kubernetes Event를 검색해 원인을 좁힌다. Loki는 경보 도구가 아니라 중앙 로그 저장·조회 계층이다.

```text
Kubernetes API
  ├── Pod logs ─────┐
  └── Events ───────┴─> Grafana Alloy -> Loki -> Grafana Explore
```

## 기술 선택

- Loki `3.7.8`: 단일 바이너리 모드, 72시간 보존
- Grafana Alloy `1.22.0`: Kubernetes API로 Pod 로그와 Event 수집
- Promtail은 2026-03-02에 EOL이므로 사용하지 않는다.
- 두 이미지의 Linux ARM64 manifest와 digest를 배포 전에 확인했다.

Alloy를 DaemonSet과 hostPath로 구성하지 않고 단일 Deployment에서 Kubernetes API를 이용한다. 이 프로젝트 규모에서는 모든 노드의 `/var/log/pods`를 마운트하는 특권을 주지 않아도 되고, 로그 수집 구조를 이해하기 쉽다는 장점이 있다. 대신 대규모 환경에서는 API Server 부하와 수집기 단일 장애점을 고려해 Helm 기반 분산 구성을 검토해야 한다.

## 보안과 저장소 범위

Loki 자체에는 인증 계층이 없다. NodePort `30100`은 UTM 실습 네트워크에서 검증할 목적으로만 사용하며 외부 인터넷에 공개하지 않는다. 실제 운영에서는 인증 프록시와 NetworkPolicy가 필요하다.

데이터는 `emptyDir` 2GiB에 저장한다. Pod가 재생성되면 로그가 사라지는 학습 환경 제한이 있다. 최종 장애 실험 증거는 `incident_collector.py` 결과와 화면·CSV를 저장소 문서에 별도 보존한다.

첫 Alloy 배포에서는 이미지 기본 사용자가 root인데 `runAsNonRoot: true`만 지정해 Kubernetes가 `CreateContainerConfigError`로 실행을 거부했다. 이미지 내부 전용 계정이 UID/GID `473`임을 확인하고 `runAsUser`, `runAsGroup`, `fsGroup`을 473으로 명시했다. root 허용으로 우회하지 않고 비root 실행 조건을 충족시켰다.

## 수집 라벨

```text
cluster=infra-ops-lab
source=pod | kubernetes-event
namespace
pod
container
node
app
job
```

고유 ID나 변경이 잦은 값을 과도한 라벨로 만들지 않는다. 로그 본문은 GenAI에 무제한 전달하지 않고 장애 시각·Namespace·Pod 범위로 제한한다.

## 설치 및 검증

`k8s-master`에서 다음 순서로 실행한다.

```bash
kubectl apply --server-side --dry-run=server -k ~/infra-ops-lab/monitoring/loki
kubectl apply -k ~/infra-ops-lab/monitoring/loki
kubectl rollout status deployment/loki -n monitoring --timeout=180s
kubectl rollout status deployment/alloy -n monitoring --timeout=180s
kubectl get pods -n monitoring -l 'app.kubernetes.io/name in (loki,alloy)' -o wide
```

Loki API와 실제 애플리케이션 로그를 확인한다.

```bash
curl -fsS http://192.168.64.8:30100/ready
curl -G -fsS http://192.168.64.8:30100/loki/api/v1/query_range \
  --data-urlencode 'query={namespace="application",app="monitoring-app"}' \
  --data-urlencode 'limit=20' \
  --data-urlencode 'direction=backward'
```

Grafana datasource 변경을 반영하려면 Grafana manifest를 다시 적용한다. Grafana 데이터가 현재 `emptyDir`이므로 Pod 재생성 시 세션이 종료되고 로그인 상태가 초기화되는 것은 예상된 동작이다.

```bash
kubectl apply -k ~/infra-ops-lab/monitoring/grafana
kubectl rollout status deployment/grafana -n monitoring --timeout=180s
```

Grafana `Explore`에서 datasource를 `Loki`로 선택한 뒤 다음 LogQL을 사용한다.

```logql
{namespace="application", app="monitoring-app"}
```

지연 시나리오에서는 다음처럼 범위를 좁힌다.

```logql
{namespace="application", app="monitoring-app"} |= "slow"
```

## 실제 검증 결과

2026-11-23에 다음을 확인했다.

- Loki `3.7.8`과 Alloy `1.22.0` Pod Ready
- 두 Pod 모두 worker2에 배치
- Loki `/ready` HTTP 200
- `namespace`, `pod`, `container`, `node`, `app`, `source` 라벨 생성
- Grafana에 UID `loki`, `readOnly=true` datasource 자동 등록
- `/api/slow` 요청 후 다음 WARN 로그 조회

```text
Artificial latency requested: 2000 ms
namespace=application
app=monitoring-app
node=k8s-worker2
source=pod
```

시간 범위를 지정하지 않은 넓은 LogQL 조회는 3GB VM 환경에서 timeout을 만들 수 있었다. 장애 조사에서는 Grafana time range 또는 API의 `start`/`end`를 장애 전후로 제한하고 `namespace`, `app`, `pod` 라벨부터 좁힌다.

## 공식 근거

- Grafana Loki 설치 문서: <https://grafana.com/docs/loki/latest/setup/install/>
- Grafana Alloy Kubernetes 로그 수집 문서: <https://grafana.com/docs/alloy/latest/collect/logs-in-kubernetes/>
- Promtail EOL 안내: <https://grafana.com/docs/loki/latest/send-data/promtail/>
