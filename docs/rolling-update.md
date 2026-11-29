# RollingUpdate v1 to v2 Experiment

실험일: 2026-09-22
관련 요구사항: `AGENTS.md` 12번 Zero-Downtime Deployment Experiment

## 목적

두 개의 application replica를 운영하면서 v1에서 v2로 순차 교체하고, 실제 연속 HTTP 요청으로 서비스 가용성과 latency를 측정한다. Kubernetes 상태만 보고 무중단을 주장하지 않는다.

## 배포 설정

```yaml
strategy:
  type: RollingUpdate
  rollingUpdate:
    maxUnavailable: 0
    maxSurge: 1
```

- `maxUnavailable: 0`: 업데이트 중 준비된 replica를 의도적으로 desired replica보다 적게 만들지 않는다.
- `maxSurge: 1`: 업데이트 중 최대 한 개의 추가 Pod를 허용한다.
- readiness probe: 준비된 새 Pod만 Service Endpoint로 사용한다.
- topology spread: 같은 revision의 두 Pod를 서로 다른 Worker에 분산한다.

## v2 이미지

```text
Image:  docker.io/dltjddn0924/monitoring-app:v2
Digest: sha256:9c1a9745ca0fc9afc1a55d17b16df9014d932a9bd4a74503efb1a49c78706248
Target: linux/arm64
```

이번 실험은 애플리케이션 기능 변경보다 인프라 배포 동작 검증이 목적이다. 같은 최소 애플리케이션을 v2 태그로 빌드하고 `APP_VERSION=v2`로 변경했다. image와 환경변수가 포함된 Pod template 변경으로 새 ReplicaSet이 생성됐다.

## 실행

연속 요청:

```bash
python3 automation/service_test.py \
  --url http://192.168.64.8:30080/api/version \
  --requests 1800 \
  --interval 0.2 \
  --timeout 2 \
  --progress-every 50 \
  --output docs/results/rolling-update-v1-to-v2-2026-09-22.csv
```

배포:

```bash
kubectl apply -f ~/kubernetes/deployment-v2.yaml
kubectl rollout status deployment/monitoring-app -n application --timeout=180s
```

## Kubernetes 관측 결과

새 ReplicaSet `monitoring-app-667f9dcc45`가 생성됐다.

```text
monitoring-app-667f9dcc45  DESIRED=2 CURRENT=2 READY=2
monitoring-app-7fc5857cd9  DESIRED=0 CURRENT=0 READY=0
```

최종 배치:

```text
monitoring-app-667f9dcc45-r5kjz  ready=true  k8s-worker1  monitoring-app:v2
monitoring-app-667f9dcc45-xxbrw  ready=true  k8s-worker2  monitoring-app:v2
```

Events에서 다음 순차 교체를 확인했다.

```text
새 ReplicaSet 0 → 1
첫 v2 Pod를 worker1에 배치하고 이미지 pull·컨테이너 시작
기존 v1 ReplicaSet 2 → 1
새 ReplicaSet 1 → 2
두 번째 v2 Pod를 worker2에 배치하고 이미지 pull·컨테이너 시작
기존 v1 ReplicaSet 1 → 0
```

두 Worker는 v2 이미지를 각각 약 3.5초와 3.1초 동안 pull했다. rollout 명령은 최종적으로 `successfully rolled out`을 반환했다.

## HTTP 측정 결과

```text
Total Requests:      1800
Successful Requests: 1798
Failed Requests:     2
Success Rate:        99.89%
Average Latency:     13.684 ms
p95 Latency:         18.627 ms
Maximum Latency:     2003.028 ms
```

응답 분포:

```text
v1: 266건
v2: 1532건
실패: 2건
```

전환 시점:

```text
첫 v2 응답: 요청 236, 2026-09-22T16:59:39.000+09:00
timeout 1:    요청 237, 2026-09-22T16:59:39.213+09:00
마지막 v1:   요청 298, 2026-09-22T16:59:54.137+09:00
timeout 2:    요청 303, 2026-09-22T16:59:55.225+09:00
```

요청 304부터 1,800까지는 모두 성공했다.

## 판정

- RollingUpdate 완료: 성공
- v1에서 v2 전환: 성공
- 두 Worker 분산 배치 복구: 성공
- 무중단 배포: 실패

두 timeout을 숨기지 않으며 99.89% 성공률을 100%로 표현하지 않는다.

## 원인 분석 경계

확인된 사실:

- 두 timeout은 v1과 v2가 교체되는 시간대에 발생했다.
- timeout 전후에는 정상 v1 또는 v2 응답이 존재했다.
- Kubernetes는 최종적으로 v2 replica 2/2를 Ready 상태로 만들었다.

가능한 원인:

- Endpoint 변경과 각 노드의 kube-proxy 규칙 반영 사이에 짧은 지연이 있었을 수 있다.
- 종료 중인 연결 또는 Pod로 패킷이 전달됐을 수 있다.

현재 증거만으로 위 가능성을 root cause로 확정하지 않는다.

## 첫 실험 이후 개선 계획

1. EndpointSlice를 watch하며 주소와 readiness 변경 시각을 저장한다.
2. master와 Worker의 시간을 동기화해 Events와 HTTP 로그를 같은 기준으로 비교한다.
3. kube-proxy 로그에서 timeout 시각의 Endpoint 규칙 변경을 확인한다.
4. `terminationGracePeriodSeconds`와 `preStop` 필요성을 근거와 함께 검토한다.
5. 같은 조건으로 다시 1,800건 이상 측정하고 성공률 100%인지 확인한다.

증거 파일: `docs/results/rolling-update-v1-to-v2-2026-09-22.csv`

## 개선 실험: 종료 전 5초 대기

첫 실험의 두 timeout이 모두 기존 Pod의 종료 시점과 가까웠다. Service의 Endpoint 제거와 노드의 네트워크 규칙 반영 사이에 짧은 지연이 있을 가능성을 시험하기 위해 다음 설정을 추가했다.

```yaml
spec:
  template:
    spec:
      terminationGracePeriodSeconds: 30
      containers:
        - name: monitoring-app
          lifecycle:
            preStop:
              exec:
                command: ["/bin/sh", "-c", "sleep 5"]
```

- `preStop`: Kubernetes가 컨테이너에 종료 신호를 보내기 전에 실행하는 hook이다.
- `sleep 5`: 애플리케이션이 요청을 받을 수 있는 상태를 잠시 유지해 Endpoint와 네트워크 규칙이 갱신될 시간을 준다.
- `terminationGracePeriodSeconds: 30`: `preStop` 실행과 애플리케이션의 정상 종료에 허용되는 전체 시간이다.

`preStop`이 포함된 Pod 2개를 먼저 준비한 후, 같은 v2 이미지를 대상으로 `kubectl rollout restart`를 실행했다. 버전 변경은 아니지만 기존 Pod 종료와 새 Pod 준비 과정은 RollingUpdate와 동일하므로 종료 동작 개선 여부를 분리해 검증할 수 있다.

연속 요청 명령:

```bash
python3 automation/service_test.py \
  --url http://192.168.64.8:30080/api/version \
  --requests 1800 \
  --interval 0.2 \
  --timeout 2 \
  --progress-every 50 \
  --output docs/results/rolling-restart-prestop5-2026-09-22.csv
```

RollingUpdate 재실행:

```bash
kubectl rollout restart deployment/monitoring-app -n application
kubectl rollout status deployment/monitoring-app -n application --timeout=180s
```

## 개선 실험 측정 결과

```text
Total Requests:      1800
Successful Requests: 1800
Failed Requests:     0
Success Rate:        100.00%
Average Latency:     12.171 ms
p95 Latency:         18.930 ms
Maximum Latency:     99.385 ms
```

Pod별 응답 수:

```text
기존 revision Pod 2개: 226건
새 revision Pod 2개:  1574건
합계:                 1800건
```

첫 새 revision 응답은 요청 195(`17:16:41.091`)에서, 마지막 기존 revision 응답은 요청 254(`17:16:53.706`)에서 확인됐다. 기존 Pod와 새 Pod가 함께 트래픽을 처리한 교체 구간을 포함해 모든 요청이 HTTP 200으로 성공했다.

## 전후 비교와 판정

| 조건 | 성공 | 실패 | 성공률 | 최대 latency |
|---|---:|---:|---:|---:|
| `preStop` 없음, v1 → v2 | 1,798 | 2 | 99.89% | 2,003.028 ms |
| `preStop: sleep 5`, v2 rolling restart | 1,800 | 0 | 100.00% | 99.385 ms |

이번 통제된 재실험에서는 측정 구간의 요청 실패가 없었으므로 **해당 실험 조건에서 무중단 RollingUpdate에 성공**했다고 판정한다. 결과는 종료 전 대기가 Endpoint 전환 구간의 연결 실패를 줄였다는 가설을 지지한다.

다만 한 번의 성공만으로 모든 환경에서 무중단을 보장하거나 첫 실험의 root cause를 확정할 수는 없다. 다음 실제 버전 배포에서도 EndpointSlice 변화와 Events를 함께 수집해 결과가 재현되는지 확인한다.

증거 파일: `docs/results/rolling-restart-prestop5-2026-09-22.csv`

## 재현 실험: v2에서 v3 실제 버전 업데이트

실험일: 2026-09-29

Prometheus p95 계산에 필요한 HTTP histogram bucket을 추가한 `monitoring-app:v3`를 배포하면서 같은 종료 보호 설정이 실제 버전 변경에서도 재현되는지 확인했다.

연속 요청 결과:

```text
Total Requests:      600
Successful Requests: 600
Failed Requests:     0
Success Rate:        100.00%
Average Latency:     6.540 ms
p95 Latency:         12.618 ms
Maximum Latency:     84.728 ms
```

응답 버전 분포:

```text
v2: 564건
v3:  36건
```

세 Pod의 응답이 기록되어 기존 ReplicaSet과 새 ReplicaSet이 함께 트래픽을 처리한 교체 구간이 측정에 포함됐다. rollout 완료 후 별도 검사에서는 v3 Pod 두 개가 각각 10건씩 처리해 최종 버전과 replica 분산도 확인했다.

첫 v1 → v2 실험의 timeout 2건과 달리 이번 실제 버전 변경은 600/600 성공했다. 따라서 종료 전 대기 설정을 적용한 무중단 결과가 rolling restart뿐 아니라 실제 v2 → v3 업데이트에서도 한 차례 재현됐다. 다만 요청 600건의 단일 실험 결과이므로 절대적인 무중단 보장으로 확대 해석하지 않는다.

증거 파일: `docs/results/prometheus-histogram-v2-to-v3-2026-09-29.csv`
