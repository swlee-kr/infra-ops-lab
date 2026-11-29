# Prometheus Alert Rules와 Alertmanager

기록일: 2026-09-29
현재 범위: Kubernetes·애플리케이션 경보 판정, 그룹화, Alertmanager 전달 경로

## 역할 분리

```text
Prometheus
→ metric을 rule과 비교
→ Pending / Firing 판정
→ Alertmanager로 전송

Alertmanager
→ alert 그룹화
→ 중복 제거
→ 반복 알림 제어
→ 로컬 Web UI/API 상태 제공
→ 복구 수명주기 관리
```

Prometheus가 임계값과 지속 시간을 판단하고 Alertmanager가 전달을 관리한다. Alertmanager 자체가 CPU·Node·Pod metric을 수집하거나 임계값을 계산하지 않는다.

## 버전과 실행 정책

| 항목 | 값 |
|---|---|
| Alertmanager | `v0.34.1` |
| Image digest | `sha256:e9733bafb1bdef9b00e25a21f8f99dc26a22224bf16641ad754d1649f4c3357a` |
| Architecture | `linux/arm64` manifest 확인 |
| Service | NodePort `30093` |
| Retention | 120시간 |
| Storage | `emptyDir` 512Mi |

한 개 replica이므로 Alertmanager cluster mesh는 비활성화했다. 현재 단계에서는 경보 흐름을 이해하고 검증하는 것이 먼저다. 이후 Alertmanager 자체의 고가용성이 필요하면 여러 replica, stable identity와 peer 구성을 별도 설계한다.

## 경보 설계

| Alert | 조건 | 지속 | 심각도 | 의미 |
|---|---|---:|---|---|
| `PrometheusTargetDown` | `up == 0` | 2분 | WARNING | exporter 또는 scrape 경로 장애 |
| `KubernetesNodeNotReady` | Node Ready가 0 | 2분 | CRITICAL | Node가 workload를 정상 관리하지 못함 |
| `ApplicationReplicasUnavailable` | available < desired | 2분 | WARNING | 애플리케이션 여유 replica 감소 |
| `ApplicationPodRestarting` | 10분 내 restart 증가 | 1분 | WARNING | 컨테이너 비정상 종료 또는 probe/resource 문제 가능성 |
| `ApplicationHighErrorRate` | 5xx 비율 > 5%, 트래픽 존재 | 5분 | WARNING | 애플리케이션 오류율 증가 |
| `ApplicationHighP95Latency` | p95 > 1초, 트래픽 존재 | 5분 | WARNING | 사용자 응답 지연 |

트래픽이 없는 상태에서 0/0 비율이나 과거 histogram 값만으로 애플리케이션 경보가 발생하지 않도록 request rate 조건을 함께 사용했다.

## Alertmanager route

```text
group_by: alertname, namespace, severity
group_wait: 30s
group_interval: 5m
repeat_interval: 4h
```

- `group_wait`: 연관 경보를 잠시 모아 한 번에 전달
- `group_interval`: 같은 그룹에 새 경보가 생겼을 때 다음 전달까지 대기
- `repeat_interval`: 해결되지 않은 동일 경보의 반복 주기

## 현재 receiver 경계

첫 배포에서는 `local-observation` receiver를 사용해 Prometheus → Alertmanager 전달과 Firing/Resolved 상태를 UI와 API로 먼저 검증했다.

외부 알림 채널은 사용자의 범위 결정에 따라 사용하지 않는다. receiver는 `local-observation`이며 Alertmanager Web UI와 API에서 active alert와 해제를 검증한다. 이 구성은 외부 메시지 전달을 증명하지 않지만, Prometheus의 경보 판정과 Alertmanager의 수신·그룹화·수명주기는 검증할 수 있다.

## 완료 기준

- Alertmanager Pod Ready
- Prometheus가 Alertmanager endpoint를 발견
- Prometheus rule 문법 검사 성공
- 정상 상태에서 의도하지 않은 Firing alert 없음
- 통제된 장애에서 Pending → Firing 전환
- Alertmanager에서 alert 수신
- 복구 후 Resolved 확인
- Alertmanager Web UI·API에서 문제·해제 상태 확인

## 현재 상태

구성 파일 생성과 다음 로컬 검증을 완료했다.

- Alertmanager `v0.34.1` multi-architecture image에서 `linux/arm64` 확인
- `amtool check-config`: route와 receiver 설정 성공
- `promtool check config`: Prometheus 설정 성공
- `promtool`: rule file 1개와 alert rule 6개 성공
- Prometheus와 Alertmanager Kustomize 렌더링 성공

로컬 promtool 컨테이너에는 Kubernetes ServiceAccount 파일이 없으므로 첫 검사에서 token file `stat` 오류가 발생했다. 읽기 전용 빈 token 파일과 macOS 시스템 CA를 동일한 경로에 마운트해 Kubernetes 런타임 환경만 모사한 뒤 설정 및 rule 문법을 검증했다.

Kubernetes 배포와 Prometheus → Alertmanager 전달 경로를 검증했다. 실제 Prometheus rule의 Pending/Firing/Resolved는 아직 통제된 장애 시나리오에서 검증해야 한다. 외부 알림은 범위에서 제외했다.

## Kubernetes 배포와 연결 검증

배포 후 다음 결과를 확인했다.

```text
Alertmanager readiness: OK
Prometheus active Alertmanager:
  http://alertmanager.monitoring.svc.cluster.local:9093/api/v2/alerts

Loaded alert rules: 6
Rule health:         all ok
Normal rule state:   all inactive
Unexpected alerts:   0
```

서비스 중단 없이 Alertmanager 수신·해제 동작을 확인하기 위해 `AlertPipelineValidation`, `severity=info` 합성 경보를 API로 전송했다. active alert 목록에서 labels, annotations와 `state=active`를 확인했다. 수동 API 해제 payload는 `endsAt >= startsAt`이어야 하며, 첫 시도에서 이 순서를 어겨 HTTP 400이 발생한 원인도 확인했다. 기존 경보가 가진 더 늦은 만료 시각은 앞당겨지지 않았고, `2026-11-24T06:04:43Z` 조회에서 active 목록이 `[]`로 바뀌어 자연 해제까지 확인했다.

이 합성 시험은 Alertmanager API 수신과 lifecycle만 검증한다. Prometheus rule의 실제 Pending → Firing은 각 통제된 장애 시나리오에서 별도로 검증해야 한다.

현재 남은 항목은 실제 Prometheus rule 장애·복구 시험이다.
