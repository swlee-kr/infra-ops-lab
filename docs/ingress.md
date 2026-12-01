# Ingress and Traffic Routing

상태: `2026-12-01 구축·통합 검증 완료`

## 구현 목적

기존 NodePort `30080`은 Service와 두 replica의 트래픽 처리를 검증하는 직접 경로다. Ingress는 그 위에 host/path 기반 HTTP 진입점을 추가한다.

```text
Mac client
  -> NGINX Ingress Controller NodePort 30081
  -> Ingress rule: app.infra-ops.local
  -> monitoring-app Service
  -> Ready EndpointSlice endpoints
  -> Pod on worker1 or worker2
```

별도의 HAProxy·Load Balancer VM·MetalLB는 추가하지 않았다. 현재 범위는 Kubernetes의 Ingress, Service, EndpointSlice, readiness 관계를 실제 트래픽으로 검증하는 것이다.

## Controller 선정

커뮤니티 `ingress-nginx`는 2026년 3월 이후 유지보수가 종료되어 신규 배포 대상으로 사용하지 않았다. 대신 Kubernetes `1.37`과 ARM64를 공식 지원하는 **F5 NGINX Ingress Controller OSS 5.8.1**을 공식 manifest tag로 고정했다.

- 설치 manifest: [`kubernetes/ingress-controller`](../kubernetes/ingress-controller)
- 애플리케이션 규칙: [`kubernetes/ingress.yaml`](../kubernetes/ingress.yaml)
- IngressClass: `nginx`
- HTTP NodePort: `30081`
- HTTPS NodePort: `30443`
- Controller 배치: `k8s-worker2`

공식 자료: [F5 NGINX Ingress Controller technical specifications](https://docs.nginx.com/nginx-ingress-controller/technical-specifications/), [manifest installation](https://docs.nginx.com/nginx-ingress-controller/install/manifests/), [ingress-nginx retirement notice](https://github.com/kubernetes/ingress-nginx)

## 구성요소 책임

| 구성요소 | 책임 |
|---|---|
| Ingress Controller | 외부 HTTP 요청을 받아 Ingress 규칙을 실제로 실행 |
| Ingress | host/path와 대상 Service의 선언적 라우팅 규칙 |
| Service | Pod 변경과 무관한 안정적인 접근점과 트래픽 전달 |
| EndpointSlice | Service가 전달할 수 있는 현재 Pod IP와 ready 상태 |
| readinessProbe | Pod가 트래픽을 받을 자격이 있는지 결정 |
| Deployment | 원하는 replica 수 유지 |

Ingress YAML만 생성해서는 트래픽이 흐르지 않는다. 같은 `ingressClassName`을 감시하는 Controller가 실제 요청을 받아 규칙을 적용해야 한다.

## 검증 결과

정상 상태에서 Ingress를 통해 200건을 전송했다.

| 항목 | 결과 |
|---|---:|
| 총 요청 | 200 |
| 성공 | 200 (100%) |
| 평균 지연 | 15.731 ms |
| p95 지연 | 18.748 ms |
| 최대 지연 | 38.827 ms |
| worker2 Pod | 103 |
| worker1 Pod | 97 |

Controller Pod는 worker2에서 `1/1 Ready`, Ingress backend는 `monitoring-app:80`, EndpointSlice는 두 replica를 Ready로 표시했다. 분포는 50:50을 가정한 값이 아니라 응답의 실제 `hostname`을 집계한 값이다.

원본: [`results/ingress-normal-baseline-20261201.csv`](results/ingress-normal-baseline-20261201.csv)

## Worker 장애 중 관찰

Worker1 VM을 중단하자 Kubernetes가 Node 상태를 `Unknown`으로 변경하기 전까지 worker1 Endpoint가 잠시 Ready로 남았다. 이 구간에 15건의 타임아웃이 발생했고, Endpoint가 `ready=false`로 변경된 뒤에는 worker2가 요청을 계속 처리했다. 복구 후 두 Endpoint가 다시 Ready가 되었고 200건 기준선에서 두 Pod가 다시 요청을 처리했다.

- 장애 구간: `2,385/2,400` 성공, `99.38%`
- 복구 기준선: `200/200` 성공, p95 `17.048 ms`
- 상세 기록: [`incidents/worker-failure.md`](incidents/worker-failure.md)

이 결과 때문에 “Worker 장애에서 즉시 failover” 또는 “항상 zero downtime”이라고 주장하지 않는다. hard node failure의 감지 지연과 stale Endpoint 기간을 포함한 실제 HTTP 결과를 가용성 판단 근거로 사용한다.

## 재현 명령

```bash
kubectl get ingressclass
kubectl get pods,svc -n nginx-ingress -o wide
kubectl get ingress -n application
kubectl get endpointslice -n application \
  -l kubernetes.io/service-name=monitoring-app -o wide

HOST_HEADER=app.infra-ops.local \
SCENARIO=ingress-normal \
./scripts/traffic-test.sh http://192.168.64.8:30081/api/test
```

| 증상 | 우선 확인 계층 |
|---|---|
| 연결 거부 | Controller Pod, Service, NodePort |
| HTTP 404 | Ingress host/path와 `Host` header |
| HTTP 502/503 | Service backend와 Ready EndpointSlice |
| 한 Pod만 응답 | 다른 Pod readiness, EndpointSlice, 표본 크기 |
