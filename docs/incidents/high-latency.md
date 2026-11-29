# Incident: Application High Latency

- 실험일: `2026-11-24`
- 대상: `monitoring-app /api/slow`
- 상태: `완료 — Firing, 로그 상관관계, 자동 해제, 서비스 영향 검증`
- 외부 알림: 프로젝트 범위에서 제외

## 1. Normal State

장애 주입 전 `/api/test`를 20회 호출했다.

- 성공: `20/20` (`100%`)
- 평균 지연: `8.118 ms`
- p95: `10.177 ms`
- 최대 지연: `41.488 ms`
- 두 애플리케이션 Pod가 모두 요청 처리

원본: [`latency-normal-baseline-20261124-150849.csv`](../results/latency-normal-baseline-20261124-150849.csv)

## 2. Failure Injection

`2026-11-24 15:09:16 KST`부터 `/api/slow`에 190개의 순차 요청을 보냈다. 이 endpoint는 시험을 위해 약 2초 지연된 응답을 반환한다.

```bash
python3 automation/service_test.py \
  --url http://192.168.64.8:30080/api/slow \
  --requests 190 \
  --interval 0.1 \
  --timeout 5 \
  --output docs/results/application-latency-20261124.csv
```

VM, Node, Pod 또는 프로세스는 중지하지 않았다. 따라서 실패 주입의 영향 범위는 `/api/slow` 요청 지연이다.

## 3. Detection

Prometheus가 `http_server_requests_seconds_bucket` histogram으로 계산한 전체 API p95가 약 `2.14초`까지 증가했다.

- 경보: `ApplicationHighP95Latency`
- 조건: p95 `> 1초`, request rate `> 0.1 req/s`
- 지속 조건: `for: 5m`
- Pending 시작: `15:09:52 KST`
- Firing 관찰: `15:15:18 KST`

Pending은 일시적 지연을 즉시 장애로 알리지 않고, 조건이 5분간 지속되는지 확인하는 단계다.

## 4. Alert

Prometheus가 Firing으로 전환한 뒤 Alertmanager가 경보를 수신했다.

```text
alertname: ApplicationHighP95Latency
state: active
startsAt: 2026-11-24T06:14:52.339Z
summary: Application p95 latency is high
```

외부 알림은 사용자의 범위 결정에 따라 사용하지 않았다. Alertmanager Web UI와 API로 active 및 해제를 검증했다.

## 5. Service Impact

느린 endpoint 자체의 측정 결과:

- 요청: `190`
- 성공: `190` (`100%`)
- 실패: `0`
- 평균: `2008.594 ms`
- p95: `2016.737 ms`
- 최대: `2110.282 ms`
- worker1 Pod: `86회`
- worker2 Pod: `104회`

Firing 중 정상 `/api/test`를 별도로 20회 호출했다.

- 성공: `20/20` (`100%`)
- 평균: `6.886 ms`
- p95: `11.143 ms`
- 최대: `28.933 ms`

따라서 성능 저하는 재현됐지만 정상 endpoint의 가용성 중단은 관찰되지 않았다.

원본:

- [`application-latency-20261124.csv`](../results/application-latency-20261124.csv)
- [`latency-normal-endpoint-during-firing-20261124-151532.csv`](../results/latency-normal-endpoint-during-firing-20261124-151532.csv)

## 6. Investigation

조사 순서는 다음과 같았다.

1. Prometheus p95 query로 지연 수치 확인
2. Prometheus alert API로 Pending/Firing 상태 확인
3. Alertmanager API로 경보 전달 확인
4. Loki에서 동일 시간대와 애플리케이션 namespace 조회
5. 정상 endpoint를 별도로 측정해 영향 범위 구분

CPU나 VM 장애로 단정하지 않고 metric과 log를 같은 시간축에서 비교했다.

## 7. Evidence

Loki에서 두 Worker의 두 Pod 모두 다음 WARN 로그를 남긴 것을 확인했다.

```text
Artificial latency requested: 2000 ms
```

대표 시각과 위치:

- `15:15:45 KST`, `k8s-worker2`, Pod `monitoring-app-85bfc7fddb-6fxbd`
- `15:15:40 KST`, `k8s-worker1`, Pod `monitoring-app-85bfc7fddb-cxnxq`

복구 후 읽기 전용 통합 상태:

- [`application-latency-recovery-context-20261124.json`](../results/application-latency-recovery-context-20261124.json)

## 8. Root Cause

확정 원인은 시험용 `/api/slow` endpoint에 의도적으로 구현된 `2000 ms` 지연이다.

근거는 다음 두 관측의 일치다.

- Metric: API p95 약 `2.14초`
- Log: `Artificial latency requested: 2000 ms`

VM, Kubernetes Node 또는 Pod 장애가 원인이라는 증거는 없었다.

## 9. Remediation

인위적인 `/api/slow` 요청 발생을 종료했다. 인프라와 애플리케이션 설정은 변경하지 않았으며 Pod 재시작도 수행하지 않았다.

## 10. Recovery

느린 요청 종료 후에도 Prometheus의 `[5m]` 계산 창에 과거 표본이 남아 경보가 잠시 유지됐다. 표본이 창에서 빠진 `15:20:57 KST`에 다음 상태를 확인했다.

- Prometheus `ApplicationHighP95Latency`: 없음
- Alertmanager active 경보: 없음
- p95 결과: `NaN` — 최근 요청 표본이 없어 계산할 값이 없다는 의미

## 11. Verification

복구 후 `/api/test` 20회를 다시 측정했다.

- 성공: `20/20` (`100%`)
- 평균: `6.550 ms`
- p95: `9.050 ms`
- 최대: `30.737 ms`
- 두 Pod 모두 요청 처리
- Kubernetes Node 조회 성공
- 애플리케이션 Pod 조회 성공
- Alertmanager active 목록 `[]`

원본: [`latency-post-recovery-20261124-152328.csv`](../results/latency-post-recovery-20261124-152328.csv)

## 12. Lessons Learned

- p95 metric만으로 원인을 확정하지 않고 Loki 로그로 의도적 2초 지연을 확인해야 한다.
- `for: 5m`은 일시적인 spike로 인한 불필요한 경보를 줄인다.
- 요청 중단 직후에도 `[5m]` rate window 때문에 경보가 일정 시간 유지되는 것은 정상이다.
- `NaN`은 반드시 장애가 아니라, 계산할 최근 표본이 없는 경우에도 발생한다.
- 느린 endpoint와 정상 endpoint를 별도로 측정해야 실제 서비스 영향 범위를 정확히 설명할 수 있다.
- 이번 시험은 외부 메시지 전송이 아니라 Prometheus와 Alertmanager 내부 경보 수명주기를 검증했다.
