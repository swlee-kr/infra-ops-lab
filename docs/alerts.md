# Zabbix 경보 설계

기록일: 2026-09-25
현재 범위: Ubuntu VM 인프라와 Kubernetes 핵심 Linux 서비스 경보

## 목적

Zabbix Trigger는 Item의 수집값을 장애 조건과 비교해 Problem과 복구 Event를 만든다. 순간적인 부하를 장애로 오인하지 않도록 임계값뿐 아니라 지속 시간을 함께 사용한다.

공식 `Linux by Zabbix agent` 템플릿은 직접 수정하지 않는다. 기본 Trigger는 그대로 재사용하고, 프로젝트에만 필요한 항목은 별도 `Infra Ops Lab Linux Services` 템플릿으로 관리한다. 이 방식은 공식 템플릿 업데이트와 프로젝트 설정을 분리하고 중복 경보를 막는다.

## 확인한 기본 Trigger

| 범주 | 조건 | Zabbix 심각도 | 사용 판단 | 운영자 확인 |
|---|---|---|---|---|
| High CPU | CPU 사용률이 90% 초과인 상태가 5분 지속 | Warning | 재사용 | `top`, `ps`로 원인 프로세스 확인 |
| High Memory | 메모리 사용률이 90% 초과인 상태가 5분 지속 | Average | 재사용 | `free -h`, `ps`로 사용량 확인 |
| Low Disk | 파일시스템 사용률이 80% 초과인 상태가 5분 지속 | Warning | 재사용 | `df -h`, `du`로 증가 경로 확인 |
| Critical Disk | 파일시스템 사용률이 90% 초과인 상태가 5분 지속 | Average | 재사용 | 공간 확보 전 쓰기 실패 위험 확인 |
| Agent unavailable | Agent unavailable 상태가 3분 지속 | Average | 재사용 | VM·네트워크·Agent 계층을 구분해 조사 |

기본 임계값은 템플릿 매크로에 저장되어 있다.

```text
{$CPU.UTIL.CRIT}=90
{$MEMORY.UTIL.MAX}=90
{$VFS.FS.PUSED.MAX.WARN}=80
{$VFS.FS.PUSED.MAX.CRIT}=90
{$AGENT.TIMEOUT}=3m
```

`min(...,5m)` 조건은 최근 5분의 최솟값도 임계값을 넘을 때만 발생한다. 따라서 5분 내내 임계값을 초과해야 하며 짧은 순간 상승은 경보가 되지 않는다.

## 프로젝트 전용 Trigger 설계

| Trigger | Metric / Item key | Threshold | Duration | Severity | 이유 | 예상 조치 |
|---|---|---:|---:|---|---|---|
| Host Unavailable | `icmpping` | 0 | 3분 | High → CRITICAL | Agent 서비스 장애와 VM·네트워크 장애를 구분 | UTM 상태, ping, 경로, VM 전원 확인 |
| kubelet Down | `systemd.unit.info["kubelet.service",ActiveState]` | `active` 아님 | 2분 | High → CRITICAL | 노드가 Pod를 관리하지 못할 가능성 | `systemctl status kubelet`, `journalctl -u kubelet` 확인 |
| containerd Down | `systemd.unit.info["containerd.service",ActiveState]` | `active` 아님 | 2분 | High → CRITICAL | 컨테이너 생성·실행 불가 가능성 | `systemctl status containerd`, `journalctl -u containerd` 확인 |

Zabbix의 `High` 심각도를 프로젝트 알림 메시지에서 `CRITICAL`로 표현한다. CPU·메모리·디스크의 용량 저하 경보는 `WARNING`, VM 또는 핵심 서비스 가용성 장애는 `CRITICAL`로 구분한다.

## 사전 검증

Zabbix Server에서 세 Agent에 읽기 전용 요청을 보내 다음 응답을 확인했다.

| Host | kubelet | containerd |
|---|---|---|
| `k8s-master` | `active` | `active` |
| `k8s-worker1` | `active` | `active` |
| `k8s-worker2` | `active` | `active` |

## Template과 Item 구현 결과

`Templates/Operating systems` 그룹에 `Infra Ops Lab Linux Services` Template을 생성하고 다음 Item을 구성했다.

| Name | Type | Key | Value type | Interval | History |
|---|---|---|---|---:|---:|
| Kubernetes: kubelet service state | Zabbix agent | `systemd.unit.info["kubelet.service",ActiveState]` | Character | 30s | 31d |
| Kubernetes: containerd service state | Zabbix agent | `systemd.unit.info["containerd.service",ActiveState]` | Character | 30s | 31d |
| Infrastructure: ICMP ping availability | Simple check | `icmpping` | Numeric unsigned | 30s | 31d |

Template을 `k8s-master`, `k8s-worker1`, `k8s-worker2`에 Link 방식으로 추가했다. 기존 `Linux by Zabbix agent`는 유지했으며 세 Host가 각각 프로젝트 Item 3개를 상속받았다.

`2026-09-25` 검증 결과:

| Host | kubelet | containerd | ICMP |
|---|---|---|---:|
| `k8s-master` | `active` | `active` | 1 |
| `k8s-worker1` | `active` | `active` | 1 |
| `k8s-worker2` | `active` | `active` | 1 |

### ICMP Item Type 오류

처음에는 `icmpping` Item을 기본값인 `Zabbix agent` Type으로 저장했다. `icmpping`은 Agent key가 아니라 Zabbix Server가 직접 실행하는 Simple check key이므로 그대로 두면 unsupported item이 된다.

DB에서 Item `type=0`을 확인해 오류를 발견했고, Type을 `Simple check`(`type=3`)로 수정했다. 이후 Zabbix Server 컨테이너의 `fping`으로 세 VM 모두 0% packet loss를 확인하고, Zabbix 이력에도 각 Host의 `icmpping=1`이 저장되는 것을 검증했다.

## 프로젝트 전용 Trigger 구현 결과

`2026-09-29`에 다음 Trigger 3개를 `Infra Ops Lab Linux Services` Template에 생성했다.

| Name | Expression | Severity | Status |
|---|---|---|---|
| Infrastructure: host is unreachable by ICMP for 3m | `max(/Infra Ops Lab Linux Services/icmpping,3m)=0` | High | Enabled |
| Kubernetes: kubelet service is not active for 2m | `count(/Infra Ops Lab Linux Services/systemd.unit.info["kubelet.service",ActiveState],2m,"eq","active")=0 and nodata(/Infra Ops Lab Linux Services/systemd.unit.info["kubelet.service",ActiveState],2m)=0` | High | Enabled |
| Kubernetes: containerd service is not active for 2m | `count(/Infra Ops Lab Linux Services/systemd.unit.info["containerd.service",ActiveState],2m,"eq","active")=0 and nodata(/Infra Ops Lab Linux Services/systemd.unit.info["containerd.service",ActiveState],2m)=0` | High | Enabled |

ICMP의 `max(...,3m)=0`은 최근 3분 동안 성공값 `1`이 한 번도 없을 때만 장애로 판단한다. kubelet과 containerd의 `count(...,"eq","active")=0`은 최근 2분 동안 `active` 값이 한 번도 없었다는 뜻이다. 여기에 `nodata(...)=0`을 결합해 Item 데이터 자체가 끊긴 경우와 서비스가 비활성인 경우를 구분했다.

DB에서 Template Trigger 3개가 `k8s-master`, `k8s-worker1`, `k8s-worker2`에 각각 상속된 것을 확인했다. 총 12개 행은 모두 `priority=4`(High), `status=0`(Enabled)이었고, 정상 상태의 활성 Problem은 없었다.

현재 Template, Item, Trigger의 정상 상태 검증과 kubelet 실패·복구 시험까지 완료했다. ICMP Trigger는 추후 Worker VM Failure 주 시나리오에서 검증하며, containerd Trigger는 불필요한 서비스 중단을 추가로 만들지 않고 해당 장애 시나리오가 필요할 때 검증한다.

## kubelet 장애·복구 시험

`2026-09-29`에 Control Plane이 아닌 `k8s-worker1`에서 kubelet만 중지해 통제된 장애를 시험했다. VM, Zabbix Agent, containerd와 실행 중인 애플리케이션 컨테이너는 중지하지 않았다.

```text
18:29:53  kubelet active 마지막 정상값
18:30:23  kubelet inactive 최초 수집
18:32:23  Zabbix High Problem 발생
18:35:23  kubelet active 재수집 및 Resolved Event 발생
```

`inactive`가 처음 수집된 직후에는 Trigger가 `OK`를 유지했고, 2분 동안 비정상 값이 계속된 후에만 `PROBLEM`으로 전환됐다. 따라서 순간적인 서비스 재시작을 장애로 오인하지 않도록 설정한 지속 조건이 실제로 동작했다.

장애 중 `http://192.168.64.10:30080/api/test`에 100회 요청한 결과는 다음과 같다.

```text
Successful Requests: 100
Failed Requests: 0
Success Rate: 100.00%
Average Latency: 5.466 ms
p95 Latency: 8.853 ms
Maximum Latency: 58.876 ms
Responding Pod: monitoring-app-6759696dc4-rzps4 (100회)
```

복구 후 같은 조건으로 다시 100회 요청했다.

```text
Successful Requests: 100
Failed Requests: 0
Success Rate: 100.00%
Average Latency: 7.517 ms
p95 Latency: 11.955 ms
Maximum Latency: 56.999 ms
Pod Request Counts:
  monitoring-app-6759696dc4-5mxzr: 56
  monitoring-app-6759696dc4-rzps4: 44
```

장애 중 서비스가 유지됐고 복구 후 두 Pod가 다시 요청을 처리한 것은 측정된 사실이다. 다만 Mac에 Kubernetes 관리자 kubeconfig가 없어 해당 시점의 Pod-to-Node 배치를 직접 조회하지 못했으므로, 응답 Pod가 어느 Worker에 있었는지는 이번 증거만으로 단정하지 않는다.

증거 파일:

- `docs/results/kubelet-down-worker1-2026-09-29.csv`
- `docs/results/kubelet-recovered-worker1-2026-09-29.csv`

## 구현 및 검증 순서

1. ~~`Infra Ops Lab Linux Services` Template을 만든다.~~ 완료
2. ~~ICMP, kubelet, containerd Item을 만든다.~~ 완료
3. ~~세 Kubernetes Host에 Template을 연결하고 정상 값을 확인한다.~~ 완료
4. ~~지속 시간이 포함된 Trigger를 만든다.~~ 완료
5. ~~안전한 대상 하나에서 통제된 실패를 주입한다.~~ 완료 (`k8s-worker1` kubelet)
6. ~~Problem 발생, 서비스 영향, 복구 Event를 확인한다.~~ 완료
7. ~~명령 출력과 화면 증거를 문서화한다.~~ 완료

실패 시험에서는 Control Plane이 아닌 Worker 하나를 대상으로 하고, 서비스를 중지하기 전에 대상·영향·복구 명령을 다시 확인한다.
