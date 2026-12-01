# Grafana 통합 대시보드

기록일: 2026-09-29
현재 범위: Prometheus 데이터소스와 Kubernetes·애플리케이션 핵심 지표 대시보드

## 역할

Grafana는 지표 수집기가 아니다. Prometheus에 저장된 시계열을 PromQL로 조회하고 운영자가 상태를 빠르게 판단할 수 있도록 시각화한다.

```text
Kubernetes / Application
          ↓ metrics
      Prometheus
          ↓ PromQL
        Grafana
          ↓
   운영 상태 판단 화면
```

현재 Zabbix는 macOS Docker Desktop에서 VM 인프라를 감시하고, Grafana는 Kubernetes 내부에서 Prometheus 지표를 표시한다. Zabbix 통합은 기본 Kubernetes·애플리케이션 화면을 먼저 검증한 뒤 추가한다.

## 구성

| 항목 | 값 | 이유 |
|---|---|---|
| Grafana | `13.2.2` | 2026-09-15 보안 수정이 포함된 최신 patch |
| Image target | `linux/arm64` | Apple Silicon UTM Worker 호환 |
| Service | NodePort `30030` | Mac에서 실습 화면 접근 |
| Prometheus URL | `http://prometheus.monitoring.svc.cluster.local:9090` | 클러스터 내부 DNS 사용 |
| Storage | `emptyDir` 1Gi | 초기 실습 단계의 단순 구성 |
| Login | Secret 기반 admin | 비밀번호를 manifest에 기록하지 않음 |

이미지는 multi-architecture digest를 고정했다.

```text
grafana/grafana:13.2.2
sha256:ac461fb352abc50da10a51c7d02462e9c05488f11f53f14b3ad79a8145f638a0
```

## 자동 프로비저닝

시작할 때 다음 항목을 파일로 자동 등록한다.

- Prometheus 데이터소스
- `Infra Ops Lab` 폴더
- `Infra Ops Lab Overview` 대시보드

UI에서 수작업한 설정은 재현하기 어렵다. 프로비저닝 파일을 사용하면 삭제 후 재배포해도 같은 데이터소스와 패널을 만들 수 있다.

## 대시보드 패널

### Kubernetes 상태

- Node Ready: 정상 기준 3
- Application Pods Running: 정상 기준 2
- Deployment Desired / Available replicas
- Application Pod restart 합계

### 애플리케이션 리소스

- Pod별 CPU 사용량
- Pod별 working-set memory

### 애플리케이션 HTTP

- URI별 request rate
- HTTP 5xx 비율
- URI별 p95 latency

임계값 색상은 상태 판단을 돕지만 경보를 대신하지 않는다. 실제 경보 지속 조건과 라우팅은 Prometheus rule과 Alertmanager에서 구성한다.

## 보안 및 리소스

- 회원가입과 anonymous access 비활성화
- admin 값은 Git 제외 대상 `.env`에서 Kubernetes Secret으로 생성
- 실습에 필요하지 않은 시작 시 추천 plugin 다운로드 비활성화
- non-root UID/GID `472` 실행
- privilege escalation 금지, Linux capability 전체 제거
- read-only root filesystem 사용
- CPU `100m/500m`, memory `192Mi/512Mi`

현재 `emptyDir`이므로 Grafana Pod가 재생성되면 사용자 설정과 UI 변경은 사라진다. 필수 데이터소스와 대시보드는 파일로 재생성되므로 학습 단계에는 충분하다. UI에서 만든 설정까지 보존해야 할 때 PVC를 도입한다.

## 배포와 검증

```bash
kubectl apply --server-side --dry-run=server -k ~/grafana
kubectl apply -k ~/grafana
kubectl rollout status deployment/grafana -n monitoring --timeout=5m
```

접속 주소:

```text
http://192.168.64.8:30030
```

완료 기준:

- Grafana Pod `Ready 1/1`
- `/api/health`의 database 상태 `ok`
- Prometheus 데이터소스 health check 성공
- `Infra Ops Lab Overview` 대시보드 자동 생성
- Node Ready 3, replica 2/2 표시
- 정상·오류·지연 요청이 request rate, 5xx, p95 패널에 반영

## 현재 상태

구성 파일 생성, dashboard JSON parsing, Kustomize 렌더링을 완료했다. 같은 ARM64 이미지를 Mac의 임시 Docker 컨테이너에서 실행해 다음 항목도 확인했다.

- `/api/health`: database `ok`, Grafana `13.2.2`
- Prometheus 데이터소스 UID `prometheus` 자동 등록
- `Infra Ops Lab` 폴더 자동 생성
- `Infra Ops Lab Overview` 대시보드 UID `infra-ops-overview` 자동 생성
- provisioning error 없음

Mac에는 Kubernetes kubeconfig가 없어 `kubectl apply --dry-run=client` 실행 시 `localhost:8080` API 검색 오류가 발생했다. Kustomize 렌더링은 성공했으며, 클러스터 API를 사용하는 Server-side dry-run은 Master에서 수행한다. 임시 검증 컨테이너는 확인 직후 제거했다.

실제 Kubernetes 배포 후 Grafana Pod `Ready 1/1`, database `ok`, Prometheus datasource health `OK`, dashboard 자동 생성을 확인했다. Kubernetes 상태 패널의 실제 값 검증은 아래에서 발견한 kube-state-metrics probe 오류를 수정한 뒤 완료한다.

### 첫 배포 검증 중 발견한 의존 구성 오류

Grafana Pod, `/api/health`, Prometheus 데이터소스 연결, dashboard 자동 생성은 성공했다. 그러나 Node Ready와 Replica 쿼리가 비어 있어 수집 계층을 역추적했고, kube-state-metrics가 잘못된 liveness port 때문에 `CrashLoopBackOff` 상태임을 확인했다.

Grafana는 저장된 값을 표시할 뿐 원본 metric을 만들지 않는다. 따라서 빈 패널이 발생하면 Grafana panel → datasource → Prometheus query → scrape target → exporter 순서로 확인해야 한다. 수정 및 근거는 `docs/prometheus.md`에 기록했다.

수정 배포 후 Grafana datasource proxy로 Node Ready `3`, 애플리케이션 available replica `2`를 조회했다. kube-state-metrics Target도 `UP=1`로 복구되어 Kubernetes 상태 패널의 데이터 경로 검증을 완료했다.

### 종료된 Pod 시계열 표시 문제

첫 화면 검증에서 CPU·메모리 패널에 현재 v3 Pod 두 개와 최근 30분 내 종료된 v2 Pod 두 개가 함께 표시됐다. Prometheus가 과거 시계열을 보존하는 것은 정상이지만, `lastNotNull` 범례 때문에 종료된 Pod도 현재 실행 중인 것처럼 보일 수 있었다.

CPU·메모리 metric을 다음 현재 상태 metric과 `namespace,pod` label로 결합했다.

```promql
max by (namespace, pod) (
  kube_pod_status_phase{namespace="application",phase="Running"} == 1
)
```

수정 PromQL을 Prometheus에서 먼저 실행해 현재 v3 Pod 두 개만 반환되는 것을 확인했다. 대시보드에는 종료된 Pod의 과거 데이터가 아닌 현재 Running Pod의 CPU·메모리만 표시된다.

수정 ConfigMap 적용 후 Grafana Pod가 교체되면서 `emptyDir`에 저장된 로그인 세션이 초기화되어 다시 로그인이 필요했다. 이는 장애가 아니라 현재 임시 스토리지 정책의 예상 동작이다. 자동 프로비저닝된 datasource와 dashboard는 새 Pod에 다시 생성됐다.

최종 화면 검증 결과:

```text
Node Ready:                3
Application Pods Running:  2
Deployment Replicas:       Available 2 / Desired 2
Application Pod Restarts:  4 (누적 시험 결과, 현재 Pod는 Running)
CPU / Memory:              현재 v3 Pod 2개만 표시
/api/slow p95:             약 2.14초
```

따라서 Prometheus datasource, Kubernetes 상태, 애플리케이션 리소스와 HTTP 지표의 Grafana 시각화 단계를 완료했다.

## 최종 화면 증거

![Grafana Infra Ops Lab Overview](images/grafana-overview.png)

캡처 화면에는 Node `3`, 애플리케이션 Pod `2`, Available/Desired replica `2/2`와 두 Pod의 CPU·메모리 시계열이 함께 표시된다. Pod restart `4`는 장애 실습 중 발생한 누적값이며, 현재 가용성은 Running Pod와 replica 패널로 별도 판단한다. `/api/slow` p95 약 `2.14s`도 같은 시간 범위에서 확인할 수 있다.
