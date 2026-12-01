# Monitoring 구축 기록

기록일: 2026-09-22
현재 범위: Zabbix Server 기반 구성과 Kubernetes 3개 Ubuntu VM의 Linux 모니터링

## 목적과 역할

Zabbix는 Kubernetes 내부 상태가 아니라 Ubuntu VM 자체의 가용성, CPU, 메모리, 디스크, 네트워크와 서비스 상태를 감시한다.

```text
k8s-master  Zabbix Agent 2 :10050 ─┐
k8s-worker1 Zabbix Agent 2 :10050 ─┼─ passive checks
k8s-worker2 Zabbix Agent 2 :10050 ─┘
                 ↑
                 │ UTM Shared Network
Mac Docker Desktop
├── Zabbix Server :10051
├── Zabbix Web    127.0.0.1:8081
└── PostgreSQL    internal :5432
```

- Agent 2: VM에서 Linux 측정값을 제공한다.
- Server: Item을 수집하고 Trigger를 평가해 Problem을 만든다.
- PostgreSQL: 구성과 수집 이력을 영구 저장한다.
- Web: Host, Item, Trigger, Problem을 조회·관리한다.

## 버전과 이미지 증거

```text
Zabbix Server: 7.0.30 LTS
Zabbix Agent 2:
- k8s-master: 7.0.30
- k8s-worker1: 7.0.30
- k8s-worker2: 7.0.31
PostgreSQL: 16.15
Architecture: ARM64
```

Worker 2는 설치 시점에 저장소에서 더 최신 패치인 `7.0.31`을 받았다. Server와 세 Agent 모두 같은 `7.0 LTS` 계열이며 실제 passive check가 성공했으므로 이 패치 버전 차이는 현재 구성에서 호환된다.

실행 당시 이미지 digest:

```text
zabbix-server-pgsql:
sha256:ed93f1bfd8b92fd117977d25a0c3fe2ab630768064bf6b4bdc9fe24f9fb2b720

zabbix-web-nginx-pgsql:
sha256:7dd12172ded7c0348136c257f0a3231feebb8211be9e8371d6a9e80674330baa

postgres:
sha256:721873c34ceb9f8d8fc265984940dc982404c105f19ad51be9fdc5970a6080ea
```

## Mac Docker 구성

구성 파일은 `monitoring/zabbix/compose.yaml`에 저장했다. 컨테이너를 한꺼번에 만들지 않고 다음 순서로 계층별 검증했다.

```text
PostgreSQL healthy
→ Zabbix Server DB 연결 및 프로세스 시작
→ Zabbix Web HTTP 200
```

PostgreSQL은 외부에 `5432`를 공개하지 않고 `zabbix-net` 내부에서만 접근한다. 데이터는 `zabbix-postgres-data` named volume에 저장해 컨테이너 재생성 후에도 유지한다.

Zabbix Web은 `127.0.0.1:8081`로 제한해 이 Mac에서만 접근할 수 있다. Agent가 능동형 검사에 사용할 Server 포트 `10051`은 VM 접근을 위해 Mac의 모든 인터페이스에 공개했다.

DB 비밀번호는 `monitoring/zabbix/.env`에만 저장하며 `.gitignore`에서 제외했다. 저장소에는 실제 값이 없는 `.env.example`만 유지한다.

## 세 노드 Agent 설치

첫 대상인 Master에서 설치·접근제어·검증 절차를 직접 이해한 뒤 같은 구성을 두 Worker에 반복 적용했다.

대상:

```text
k8s-master:  Ubuntu Server 24.04 LTS / arm64 / 192.168.64.8
k8s-worker1: Ubuntu Server 24.04 LTS / arm64 / 192.168.64.9
k8s-worker2: Ubuntu Server 24.04 LTS / arm64 / 192.168.64.10
```

Zabbix 7.0 Ubuntu ARM64 공식 저장소를 등록하고 `zabbix-agent2`를 설치했다. 서비스는 `enabled`와 `active`, TCP `10050` LISTEN 상태임을 확인했다.

Agent 설정:

```ini
Server=192.168.64.1
ServerActive=192.168.64.1:10051
Hostname=<각 노드의 hostname>
```

- `Server`: passive check 요청을 허용할 실제 출발지 주소
- `ServerActive`: active check 목록을 요청할 Zabbix Server 주소
- `Hostname`: Zabbix Web의 Host name과 일치하는 식별자

설정 전 원본은 `/etc/zabbix/zabbix_agent2.conf.before-infra-lab`에 백업했다.

## 오류와 원인 분석

### Server의 agent.ping 요청 거부

초기 요청 결과:

```text
ZBX_NOTSUPPORTED: Agent dropped connection because of access permissions
```

Agent 로그:

```text
connection from "192.168.64.1" rejected, allowed hosts: "127.0.0.1"
```

이 결과로 네트워크 경로와 `10050` 연결은 정상이고 Agent 접근제어가 실패 계층임을 확인했다. Docker의 Zabbix Server가 UTM VM에서 `192.168.64.1`로 보이는 것을 근거로 `Server=192.168.64.1`만 허용했다. 전체 네트워크를 허용하지 않았다.

수정 후 Zabbix Server 컨테이너에서 검증한 결과:

```text
agent.ping     = 1
system.hostname = k8s-master
agent.version  = 7.0.30
```

### Host 생성 시 Agent interface 누락

첫 Host 생성 시 다음 오류가 발생했다.

```text
Cannot inherit item ... because a host interface of type "Agent" is required.
```

원인은 `Linux by Zabbix agent` 템플릿을 선택했지만 Agent가 위치한 주소를 등록하지 않은 것이었다. Host 이름은 논리 식별자이고 Agent interface는 실제 접속 주소이므로 둘 다 필요하다.

## Zabbix Host 구성

| Host name | Visible name | Agent interface | Agent version |
|---|---|---|---|
| `k8s-master` | Kubernetes Master | `192.168.64.8:10050` | `7.0.30` |
| `k8s-worker1` | Kubernetes Worker 1 | `192.168.64.9:10050` | `7.0.30` |
| `k8s-worker2` | Kubernetes Worker 2 | `192.168.64.10:10050` | `7.0.31` |

세 Host 공통 설정:

```text
Host group:   Linux servers
Template:     Linux by Zabbix agent
Monitored by: Server
Status:       Enabled
```

Zabbix DB에서 읽기 전용으로 확인한 결과:

| Host | Agent availability | Interface error | `agent.ping` |
|---|---:|---|---:|
| `k8s-master` | 1 | 없음 | 1 |
| `k8s-worker1` | 1 | 없음 | 1 |
| `k8s-worker2` | 1 | 없음 | 1 |

따라서 세 노드 모두 Host 생성, Agent 접속, Item 수집, 이력 저장까지 정상 동작한다. 새 Host는 처음에 기본 Item 43개와 Trigger 15개만 보일 수 있다. 디스크와 네트워크 인터페이스를 찾는 Low-Level Discovery가 실행되면 발견된 장치별 Item, Trigger, Graph가 추가된다.

### 최종 Host 화면 증거

![Zabbix Kubernetes hosts](images/zabbix-kubernetes-hosts.png)

최종 화면은 프로젝트 호스트만 `Kubernetes` 이름으로 필터링한 결과다. Master와 Worker 2대가 각각 고유한 Agent interface를 사용하며, 세 호스트 모두 `Enabled`, 녹색 `ZBX` 상태이고 Linux Item 96개가 수집된다. 이는 단순 Host 등록이 아니라 Agent 연결과 Item 수집이 현재 정상임을 보여준다.

## 실제 Item 수집 검증

연결 확인용 `agent.ping`에 그치지 않고 CPU, 메모리, 루트 파일시스템, 기본 네트워크 인터페이스의 최근 이력을 Zabbix DB에서 읽기 전용으로 확인했다. 다음 값은 `2026-09-22` 검증 시점의 스냅샷이며 부하에 따라 계속 변한다.

| Host | CPU 사용률 | 사용 가능 메모리 | `/` 디스크 사용률 | `enp0s1` 수신량 |
|---|---:|---:|---:|---:|
| `k8s-master` | 12.55% | 73.65% | 26.47% | 5,600 bps |
| `k8s-worker1` | 2.29% | 82.39% | 25.85% | 5,192 bps |
| `k8s-worker2` | 2.20% | 82.61% | 25.86% | 5,888 bps |

확인한 Item key:

```text
system.cpu.util
vm.memory.size[pavailable]
vfs.fs.dependent.size[/,pused]
net.if.in["enp0s1"]
```

`vm.memory.size[pavailable]`은 **사용률이 아니라 사용 가능한 메모리 비율**이다. 예를 들어 73.65% available은 단순 환산 시 약 26.35% used다. `enp0s1`은 각 VM이 UTM Shared Network에 연결되는 기본 인터페이스이며, `cni0`과 `flannel.1`은 Kubernetes Pod 네트워크용 인터페이스다.

## 핵심 개념

```text
Host
→ 감시 대상 서버

Item
→ CPU, 메모리, disk, agent.ping 같은 측정 항목

Trigger
→ Item 값이 운영 기준을 위반했는지 평가하는 조건

Problem
→ Trigger 조건이 참이 되어 발생한 운영 이벤트

Action
→ Problem 발생·복구 때 알림을 전달하는 규칙
```

## 다음 단계

기본 Linux Trigger와 프로젝트 전용 Trigger의 임계값·지속 시간·심각도·운영자 조치는 `docs/alerts.md`에 구현 결과까지 기록했다. kubelet 중단·복구 시험은 완료했으며, 남은 핵심 시험은 `docs/runbook.md`의 CPU 과부하와 worker1 VM 장애다. 두 시험에서 Zabbix Problem/Resolved, HTTP CSV, Prometheus·Alertmanager 경보를 같은 시간축으로 수집한다.
