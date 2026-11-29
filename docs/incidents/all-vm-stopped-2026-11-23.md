# Incident: All UTM Kubernetes VMs Stopped

발생일: 2026-11-23
상태: 복구 완료, 직접 원인 미확정

## 1. Normal State

Loki·Alloy·Grafana 배포 후 Node 3/3 Ready, 모든 monitoring Deployment 1/1 Available, 외부 진입점 HTTP 200을 확인했다.

## 2. Failure Injection

의도적인 장애 주입은 없었다. LogQL 조회 지연을 조사하던 중 세 Kubernetes VM이 모두 응답하지 않았다.

## 3. Detection

애플리케이션, Prometheus, Grafana, Alertmanager, Loki NodePort와 SSH가 동시에 응답하지 않았다. 단일 Pod 또는 단일 Worker 문제와 다른 패턴이었다.

## 4. Alert

Zabbix Web은 Mac Docker에서 계속 HTTP 200이었다. 외부 알림은 프로젝트 범위에서 제외했으므로 수신 여부를 평가하지 않는다.

## 5. Service Impact

세 Kubernetes VM 정지 동안 NodePort 서비스에 접근할 수 없었다. 정지 구간의 연속 HTTP CSV를 시작하기 전 발생해 정확한 요청 손실 수치는 측정하지 못했다.

## 6. Investigation

UTM UI와 CLI를 확인했다.

```text
k8s-master  stopped
k8s-worker1 stopped
k8s-worker2 stopped
```

이 결과로 Kubernetes 내부가 아니라 VM 전원 계층이 실패한 사실을 확인했다.

## 7. Evidence

- `utmctl list`: 세 대상 VM 모두 `stopped`
- 시작 후: 세 VM 모두 `started`
- Master `containerd`, `kubelet`: `active`
- Kubernetes Node: 3/3 `Ready`
- 비정상 phase Pod: 0개
- 복구 후 외부 진입점 6개: HTTP 200
- 복구 후 CSV: `docs/results/post-vm-restart-baseline-20261123-153120.csv`

## 8. Root Cause

세 VM이 정지한 직접 원인은 현재 증거만으로 확정하지 않는다. 리소스 압박, 사용자 조작, UTM 종료 여부는 확인되지 않은 가설이므로 사실로 기록하지 않는다.

## 9. Remediation

Control Plane만 임의로 재부팅하지 않고 UTM 상태를 확인한 뒤 `k8s-master`, `k8s-worker1`, `k8s-worker2`만 명시적으로 시작했다. 사용하지 않는 `Ubuntu` VM은 시작하지 않았다.

## 10. Recovery

Master SSH 복구 후 systemd, Node, Pod 순서로 확인했다. 모든 기존 Pod는 각 Node에서 재시작됐고 Kubernetes Node 3개가 Ready로 복귀했다.

## 11. Verification

```text
Application:  HTTP 200
Prometheus:   HTTP 200
Grafana:      HTTP 200
Alertmanager: HTTP 200
Loki:         HTTP 200
Zabbix Web:   HTTP 200

HTTP requests: 20/20 success
Responding replicas: worker1 Pod + worker2 Pod
```

## 12. Lessons Learned

- 하나의 API timeout만 보고 해당 도구 장애로 단정하면 안 된다.
- 여러 계층이 동시에 끊기면 VM·네트워크 같은 공통 의존성을 먼저 확인한다.
- VM 시작만으로 복구를 선언하지 않고 systemd, Node Ready, replica, HTTP, monitoring 순서로 검증한다.
- 영구적인 원인 규명을 위해 다음 발생 시 macOS·UTM 로그와 연속 서비스 시험을 동시에 수집해야 한다.
