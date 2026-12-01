# Architecture

## 전체 구조

```text
MacBook (ARM64)
├── Docker Desktop
│   └── Zabbix Server + Web + PostgreSQL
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
        ├── NGINX Ingress Controller
        ├── Grafana
        ├── Loki
        └── Grafana Alloy
```

## 요청과 관측 흐름

```text
Client -> Ingress NodePort 30081 -> Ingress rule -> Service -> Ready Pod A/B

Linux VM -> Zabbix Agent -> Zabbix Server -> Trigger -> Action
Kubernetes/App -> Prometheus -> Alert Rule -> Alertmanager Web UI/API
Pod logs/Events -> Alloy -> Loki -> Grafana Explore
Prometheus + Loki -> Grafana Dashboard/Explore
```

Ingress는 `app.infra-ops.local` host rule을 `monitoring-app:80` Service로 연결한다. Service의 EndpointSlice는 readiness를 통과한 Pod만 트래픽 대상으로 표시한다. Controller는 ARM64를 지원하는 F5 NGINX Ingress Controller OSS `5.8.1`이며 worker1 장애 시험과 감시 경로가 동시에 사라지지 않도록 worker2에 고정했다.

## 애플리케이션 고가용성

`monitoring-app`은 2개 복제본을 worker1과 worker2에 분산한다. `topologySpreadConstraints`가 같은 버전의 두 Pod를 서로 다른 hostname에 배치하고, `maxUnavailable: 0`인 RollingUpdate가 배포 중 최소 2개 가용 복제본을 유지한다. readinessProbe를 통과한 Pod만 Service Endpoint가 되며 livenessProbe 실패 시 kubelet이 컨테이너를 재시작한다.

PodDisruptionBudget `minAvailable: 1`은 자발적 중단에서 최소 한 Pod를 보호한다. VM 전원 장애 같은 비자발적 장애 자체를 막지는 못한다.

## 모니터링 배치 결정

주 포트폴리오 시험 대상은 `k8s-worker1` VM 장애다. 초기 자동 스케줄 결과 Grafana, Alertmanager, kube-state-metrics가 worker1에 몰려 있어 감시 대상과 감시기가 동시에 사라지는 문제가 있었다.

실측한 Master 메모리는 약 3.1GB 중 1.35GB 사용, Pod memory request 약 304MB였다. 모든 도구를 Master에 배치하면 여유가 작아지므로 다음처럼 나눴다.

- 장애 탐지·경보에 필수: Master
  - Prometheus
  - kube-state-metrics
  - Alertmanager
- 시각화·로그 계층: worker2
  - Grafana
  - Loki
  - Alloy

Control Plane taint는 일반 애플리케이션을 막는다. 위 세 모니터링 Pod에만 명시적 toleration과 nodeSelector를 부여했다. 애플리케이션 Pod에는 toleration이 없으므로 계속 두 Worker에만 배치된다.

## 현재 한계

애플리케이션은 worker 하나의 장애를 견딜 수 있지만 모니터링 스택은 각 구성요소가 단일 복제본이다. 따라서 이 설계는 worker1 주 시나리오의 독립적인 관측에는 적합하지만 다음을 의미하지 않는다.

- Control Plane 자체의 고가용성
- Prometheus·Loki 저장소의 고가용성
- worker2 장애 중 Grafana·Loki 가용성
- 단일 Ingress Controller Pod와 worker2의 고가용성
- 영구 볼륨 장애 대응

실제 운영 환경에서는 홀수 개 Control Plane, 별도 모니터링 노드, 영구 스토리지, Alertmanager 클러스터링과 백업이 필요하다. 포트폴리오에서는 이 차이를 숨기지 않고 “애플리케이션 서비스 연속성”과 “모니터링 자체 HA”를 구분한다.
