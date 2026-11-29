# VM 및 기본 네트워크 구성 기록

## 구성 목적

Kubernetes를 설치하기 전에 세 Ubuntu VM이 서로 다른 서버로 식별되고, MacBook·VM·인터넷 사이에서 통신할 수 있는지 확인한다.

## 호스트 및 가상화 환경

- Host: Apple Silicon MacBook (ARM64, CPU 8코어, RAM 16GB)
- Hypervisor: UTM 4.7.5
- Guest OS: Ubuntu Server 24.04.5 LTS ARM64
- Network mode: UTM Shared Network
- Default gateway: `192.168.64.1`
- VM 사양: 각 2 vCPU, RAM 3GB, 30GiB 동적 디스크

## VM 식별 정보

| 역할 | Hostname | DHCP 예약 IPv4 | MAC 주소 | machine-id | SSH ED25519 지문 |
|---|---|---|---|---|---|
| Control Plane | `k8s-master` | `192.168.64.8` | `e6:df:85:d0:f4:c0` | `6aac656465984bd1b06747bcc619b2ae` | `SHA256:v80r1Dwgurn0lvSlJPkb/8yuSyqnUiooO1f+nVesl9Y` |
| Worker 1 | `k8s-worker1` | `192.168.64.9` | `52:e8:9a:f5:0e:d2` | `cbef233707914ab894f6b24be8514da5` | `SHA256:gwjnu6myYpRT1EejEAKdFLDZbgtD6PWMCwB0qhdfsd0` |
| Worker 2 | `k8s-worker2` | `192.168.64.10` | `56:74:17:88:aa:41` | `d09664c568394af1a19ef01b635ea84f` | `SHA256:cc3fvrErYOB0B5gZ181gjAZQCcBfx+G9fnE3IkwL4PQ` |

세 IPv4 주소는 Mac의 DHCP 서버에서 MAC 주소를 기준으로 예약했으며, 각 VM을 재부팅한 후에도 동일한 주소를 받는 것을 확인했다.

## Master 초기 설정

- OpenSSH Server 활성화
- 시간대 `Asia/Seoul`
- NTP 활성화 및 동기화 확인
- 설치 패키지 업데이트 완료
- LVM 논리 볼륨과 파일시스템을 설치 디스크의 남은 공간까지 확장

루트 파일시스템 확장 명령:

```bash
sudo lvextend -l +100%FREE -r /dev/ubuntu-vg/ubuntu-lv
```

확인 결과:

```text
루트 파일시스템: 약 27GB
사용 가능 공간: 약 20GB
VG 미할당 공간: 0
```

## 복제 VM의 시스템 정체성 분리

UTM에서 정지된 Master를 복제하여 Worker VM을 만들었다. VM 이름과 MAC 주소만 달라도 Ubuntu 내부의 hostname, machine-id, SSH 호스트 키는 그대로 복제되므로 각각 변경했다.

### 1. Hostname 변경

```bash
sudo hostnamectl set-hostname k8s-worker1  # Worker 1에서 실행
sudo hostnamectl set-hostname k8s-worker2  # Worker 2에서 실행
```

Hostname은 사람이 서버의 역할을 구분하고 Kubernetes가 노드 이름을 정할 때 사용하는 시스템 이름이다.

### 2. machine-id 재생성

각 Worker에서 기존 값을 백업한 후 재생성했다.

```bash
sudo cp /etc/machine-id /root/machine-id.cloned-backup
sudo rm -f /var/lib/dbus/machine-id
sudo truncate -s 0 /etc/machine-id
sudo systemd-machine-id-setup
cat /etc/machine-id
```

`machine-id`는 운영체제와 일부 서비스가 시스템을 구분하는 고유 식별자이다. 복제된 값을 유지하면 DHCP 및 시스템 관리 도구가 서로 다른 VM을 같은 시스템으로 오인할 수 있다.

### 3. SSH 호스트 키 재생성

각 Worker에서 복제된 키를 백업하고 새 키를 생성했다.

```bash
sudo mkdir -p /root/ssh-host-keys-cloned-backup
sudo mv /etc/ssh/ssh_host_* /root/ssh-host-keys-cloned-backup/
sudo ssh-keygen -A
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

SSH 호스트 키는 클라이언트가 접속 대상 서버의 신원을 확인하는 서버 신분증이다. 세 노드의 ED25519 지문이 서로 다른 것을 확인했다.

## 네트워크 검증

Worker 2에서 다음 경로를 검사했다.

```bash
ping -c 3 192.168.64.8
ping -c 3 192.168.64.9
ping -c 3 192.168.64.1
ping -c 3 1.1.1.1
getent hosts archive.ubuntu.com
```

검증 결과:

| 검사 | 결과 | 의미 |
|---|---|---|
| Worker 2 → Master | 3/3 응답, 0% 손실 | VM 간 통신 정상 |
| Worker 2 → Worker 1 | 3/3 응답, 0% 손실 | Worker 간 통신 정상 |
| Worker 2 → Gateway | 3/3 응답, 0% 손실 | UTM 가상 네트워크 경로 정상 |
| Worker 2 → `1.1.1.1` | 3/3 응답, 0% 손실 | 외부 인터넷 경로 정상 |
| DNS 조회 | 주소 반환 | DNS 이름 해석 정상 |

MacBook에서 세 VM 모두에 SSH로 접속할 수 있음을 확인했다.

## DHCP 예약을 이용한 IP 안정화

### 배경

UTM Shared Network는 Mac의 `bootpd` DHCP 서비스를 사용한다. 로컬 설정을 확인한 결과 네트워크는 `192.168.64.0/24`, 게이트웨이는 `192.168.64.1`, 동적 할당 범위는 `192.168.64.2–254`였다.

이 범위 안에서 Ubuntu에만 임의의 고정 IP를 지정하면 DHCP 서버가 같은 주소를 다른 장치에 줄 수 있다. 따라서 Ubuntu의 DHCP 사용은 유지하고 Mac의 `/etc/bootptab`에 MAC/IP 고정 바인딩을 등록했다.

### 예약 설정

```text
#
# UTM Kubernetes lab DHCP reservations
#
%%
k8s-master  1  e6:df:85:d0:f4:c0  192.168.64.8   -
k8s-worker1 1  52:e8:9a:f5:0e:d2  192.168.64.9   -
k8s-worker2 1  56:74:17:88:aa:41  192.168.64.10  -
```

`bootpd`는 정적 바인딩에 포함된 주소를 동적 주소 풀에서 자동 제외한다. VM은 DHCP를 계속 사용하므로 주소뿐 아니라 게이트웨이와 DNS 정보도 자동으로 받는다.

설정을 다시 읽도록 다음 명령을 실행했다.

```bash
sudo killall -HUP bootpd
```

실행 시 `No matching processes were found`가 출력됐다. 요청이 없어 `bootpd` 프로세스가 대기 종료된 상태였으며, 다음 DHCP 요청 때 자동으로 시작되어 설정을 읽으므로 구성 실패가 아니다.

### 재부팅 검증

각 노드를 한 대씩 재부팅하여 다른 노드의 가용성을 유지하면서 예약 결과를 검사했다.

| 노드 | 재부팅 전 | 재부팅 후 | 결과 |
|---|---|---|---|
| `k8s-master` | `192.168.64.8` | `192.168.64.8` | 유지됨 |
| `k8s-worker1` | `192.168.64.9` | `192.168.64.9` | 유지됨 |
| `k8s-worker2` | `192.168.64.10` | `192.168.64.10` | 유지됨 |

UTM 로그인 화면, `/var/db/dhcpd_leases`, `arp -an`의 IP/MAC 대응을 사용해 결과를 확인했다.

## 발생한 문제와 원인

### Worker 재부팅 후 IP 변경

`machine-id`를 새로 만들자 Worker 1은 `.8`에서 `.9`, Worker 2는 `.8`에서 `.10`으로 주소가 변경되었다.

원인은 Shared Network의 DHCP가 새 시스템 식별 정보와 고유 MAC 주소를 기준으로 별도의 임대를 부여했기 때문이다. `arp -an` 결과의 MAC 주소를 UTM 설정과 대조하여 각 VM의 새 IP를 식별했다.

### 기존 IP로 SSH 접속 시간 초과

재부팅 후 이전 IP로 접속해 `Operation timed out`이 발생했다. SSH 서비스 고장이 아니라 VM의 DHCP 주소가 바뀐 것이 원인이었다. 새 IP를 확인한 후 정상 접속했다.

### UEFI USB 부팅 실패 문구

부팅 중 `failed to load ... QEMU USB HARDDRIVE`가 표시됐지만 이후 Ubuntu가 설치된 가상 디스크에서 정상 부팅됐다. 빈 가상 USB 장치를 건너뛴 부팅 순서 기록이며 설치 실패가 아니다.

## 노드 이름 해석 구성

### 왜 필요한가

초기에는 master에서 `k8s-master`가 실제 네트워크 주소가 아닌 `127.0.1.1`로 해석됐고, `k8s-worker1`과 `k8s-worker2`는 해석되지 않았다. IP 주소만으로도 통신할 수 있지만, Kubernetes 운영과 장애 조사에서는 노드 이름과 주소의 대응이 일관되어야 구성을 이해하고 명령 결과를 추적하기 쉽다.

별도의 내부 DNS 서버를 운영하지 않는 현재 규모에서는 각 VM의 `/etc/hosts`에 동일한 매핑을 두는 단순한 방식을 선택했다.

### 적용 방법

각 노드에서 기존 파일을 먼저 백업했다.

```bash
sudo cp -p /etc/hosts /etc/hosts.before-kubernetes-20260922
```

복제 당시의 이름을 loopback 주소에 연결하던 `127.0.1.1` 항목을 주석 처리하고 다음 매핑을 추가했다.

```text
192.168.64.8  k8s-master
192.168.64.9  k8s-worker1
192.168.64.10 k8s-worker2
```

`127.0.0.1 localhost`와 기존 IPv6 기본 항목은 유지했다. `127.0.1.1`은 해당 VM 내부만 가리키므로 노드 간 통신 주소로 사용할 수 없다.

### 검증

각 노드에서 이름이 올바른 IPv4 주소로 변환되는지 확인했다.

```bash
getent hosts k8s-master
getent hosts k8s-worker1
getent hosts k8s-worker2
```

이름 해석과 실제 네트워크 통신을 함께 확인하기 위해 각 노드에서 다른 두 노드를 호스트명으로 ping했다.

| 출발 노드 | 대상 | 해석된 주소 | 결과 |
|---|---|---|---|
| `k8s-master` | `k8s-worker1`, `k8s-worker2` | `.9`, `.10` | 각 2/2 응답, 0% 손실 |
| `k8s-worker1` | `k8s-master`, `k8s-worker2` | `.8`, `.10` | 각 2/2 응답, 0% 손실 |
| `k8s-worker2` | `k8s-master`, `k8s-worker1` | `.8`, `.9` | 각 2/2 응답, 0% 손실 |

### 복제 VM에서 발견한 설정 불일치

Worker의 시스템 hostname은 각각 `k8s-worker1`, `k8s-worker2`였지만 `/etc/hosts`에는 원본 VM의 `127.0.1.1 k8s-master`가 남아 있었다. `hostnamectl`로 hostname을 바꿔도 `/etc/hosts` 내용은 자동으로 동기화되지 않기 때문이다.

이는 VM 복제 후 `hostname`, `machine-id`, SSH 호스트 키뿐 아니라 이름 해석 설정도 별도로 확인해야 한다는 운영상 교훈이다. 기존 loopback 매핑을 제거하고 세 노드의 실제 예약 주소를 등록하여 해결했다.

## Kubernetes 사전 준비: Swap 비활성화

### 왜 필요한가

세 VM에는 Ubuntu 설치 과정에서 약 2.7 GiB의 `/swap.img`가 생성되어 있었다. Swap은 RAM이 부족할 때 디스크 일부를 임시 메모리처럼 사용하는 기능이지만, 기본 kubelet 설정은 swap이 활성화된 노드에서 시작하지 않는다. 따라서 kubeadm으로 클러스터를 구성하기 전에 모든 노드의 swap을 비활성화했다.

### 적용 방법

각 노드에서 먼저 원본 설정을 백업했다.

```bash
sudo cp -p /etc/fstab /etc/fstab.before-kubernetes-20260922
```

현재 실행 중인 swap을 즉시 중지했다.

```bash
sudo swapoff -a
```

재부팅할 때 `/swap.img`가 다시 활성화되지 않도록 `/etc/fstab`의 다음 항목을 주석 처리했다.

```text
#/swap.img none swap sw 0 0
```

`swapoff -a`는 현재 상태만 변경하고, `/etc/fstab` 수정은 다음 부팅에도 설정을 유지한다. 두 작업을 모두 해야 즉시 적용과 영구 적용이 함께 충족된다.

### 적용 직후 검증

각 노드에서 다음 명령으로 현재 상태, 영구 설정, 백업 파일을 확인했다.

```bash
swapon --show
free -h
grep -n swap /etc/fstab
sudo ls -l /etc/fstab.before-kubernetes-20260922
```

검증 기준은 다음과 같다.

- `swapon --show`에 항목이 없어야 한다.
- `free -h`의 Swap 전체 용량이 `0B`여야 한다.
- `/etc/fstab`의 `/swap.img` 항목이 `#`으로 시작해야 한다.
- 복구용 백업 파일이 존재해야 한다.

### 재부팅 후 영구 적용 검증

한 번에 한 노드만 재부팅한 뒤 다시 SSH로 접속하여 `hostnamectl --static`, `swapon --show`, `free -h`를 실행했다.

| 노드 | 호스트명 확인 | `swapon --show` | `free -h` Swap | 결과 |
|---|---|---|---|---|
| `k8s-master` | 일치 | 출력 없음 | `0B` | 영구 적용 성공 |
| `k8s-worker1` | 일치 | 출력 없음 | `0B` | 영구 적용 성공 |
| `k8s-worker2` | 일치 | 출력 없음 | `0B` | 영구 적용 성공 |

노드를 한 대씩 재부팅한 이유는 변경 대상을 명확히 확인하고, 앞으로 고가용성 환경에서 여러 서버를 동시에 중단하지 않는 운영 습관을 익히기 위해서다.

### 발생한 오류와 원인

worker2 재부팅 뒤 Mac 터미널에 다음 메시지가 출력됐다.

```text
zsh: command not found: hostnamectl
```

SSH 접속 명령과 Linux 확인 명령을 한꺼번에 붙여 넣으면서 `hostnamectl`이 로컬 셸 입력 대기열에 남았고, SSH가 종료된 뒤 macOS에서 실행된 것이 원인이었다. VM이나 swap 설정 오류는 아니었다. 이후 SSH 접속을 먼저 완료하고 원격 프롬프트를 확인한 다음 Linux 명령을 실행해 해결했다.

## Kubernetes 사전 준비: 커널 모듈과 Pod 네트워크

### 왜 필요한가

Kubernetes Pod는 노드의 물리 네트워크에 바로 연결되지 않고 CNI가 만든 가상 네트워크와 Linux 브리지를 통해 통신한다. 또한 containerd는 여러 이미지 레이어를 하나의 컨테이너 파일시스템으로 표시해야 한다. 이를 위해 세 노드에 다음 커널 기능을 준비했다.

- `overlay`: 컨테이너 이미지의 계층형 파일시스템을 하나로 합친다.
- `br_netfilter`: Linux 브리지를 통과하는 Pod 패킷을 netfilter/iptables 규칙이 검사할 수 있게 한다.
- `net.ipv4.ip_forward = 1`: 노드가 Pod 네트워크와 다른 노드/외부 네트워크 사이의 패킷을 전달하게 한다.

이 설정이 없으면 VM끼리 ping이나 SSH는 정상이어도 Pod 간 통신, Kubernetes Service 트래픽, Pod의 외부 접속이 실패할 수 있다. 호스트 네트워크와 Pod 네트워크는 서로 다른 계층이므로 각각 확인해야 한다.

### 적용 방법

세 노드의 `/etc/modules-load.d/k8s.conf`에 다음을 저장했다.

```text
overlay
br_netfilter
```

이 파일은 재부팅할 때도 두 모듈을 자동으로 로드하기 위한 영구 설정이다. 현재 실행 중인 커널에는 재부팅 없이 즉시 적용했다.

```bash
sudo modprobe overlay
sudo modprobe br_netfilter
```

`/etc/sysctl.d/k8s.conf`에는 Pod 네트워크용 커널 변수를 저장했다.

```text
net.bridge.bridge-nf-call-iptables = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.ip_forward = 1
```

파일은 재부팅 후의 영구 설정을 위해 사용했고, 다음 명령으로 현재 커널에도 즉시 적용했다.

```bash
sudo sysctl --system
```

### 검증 결과

Worker 노드에서 설정 전 `net.ipv4.ip_forward = 0`과 두 모듈의 미로드 상태를 확인했다. 설정 후 `lsmod`에서 `overlay`, `br_netfilter`가 모두 표시됐다. 세 노드의 `sysctl --system` 적용 출력에서 다음 값을 확인했다.

```text
net.bridge.bridge-nf-call-iptables = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.ip_forward = 1
```

이로써 즉시 적용은 확인했다. 재부팅 후 자동 로드와 sysctl 영구 적용은 containerd 설치 후 노드별 점검에서 다시 확인할 예정이다.

## containerd 설치와 cgroup 구성

### 왜 containerd를 사용하는가

Kubernetes의 kubelet은 Pod와 Container의 원하는 상태를 관리하지만 컨테이너 이미지를 받고 프로세스를 실행하는 작업은 컨테이너 런타임에 위임한다. 이 프로젝트에서는 kubelet과 CRI(Container Runtime Interface)로 통신하는 `containerd`를 사용한다.

Docker는 애플리케이션 이미지를 빌드하고 로컬에서 테스트하는 용도로 추후 사용하며, Kubernetes 노드의 런타임은 containerd로 분리했다.

### 설치

세 노드에서 Ubuntu 패키지 저장소를 통해 ARM64용 containerd를 설치했다.

```bash
sudo apt update
sudo apt install -y containerd
```

Ubuntu의 `apt`는 게스트 OS의 `aarch64` 아키텍처에 맞는 패키지를 선택한다. 설치 후 출력된 `Scanning processes` 메시지는 업데이트로 인해 재시작이 필요한 프로세스를 Ubuntu가 점검하는 정상 과정이다.

### systemd cgroup 구성

cgroup은 CPU와 메모리 같은 자원을 프로세스 그룹별로 측정하고 제한하는 Linux 커널 기능이다. Kubernetes의 Pod resource request/limit을 일관되게 처리하기 위해 Ubuntu의 서비스 관리자인 systemd와 containerd가 같은 cgroup 방식을 사용하도록 구성했다.

설치된 containerd 버전에 맞는 기본 설정을 생성한 뒤 `SystemdCgroup`을 활성화했다.

```bash
sudo mkdir -p /etc/containerd
containerd config default | sudo tee /etc/containerd/config.toml >/dev/null
sudo sed -i 's/SystemdCgroup = false/SystemdCgroup = true/' /etc/containerd/config.toml
sudo systemctl restart containerd
sudo systemctl enable containerd
```

- `containerd config default`: 현재 설치된 버전의 기본 설정을 생성한다.
- `SystemdCgroup = true`: containerd가 systemd를 통해 cgroup을 관리하게 한다.
- `restart`: 변경한 설정을 현재 서비스에 적용한다.
- `enable`: VM 재부팅 후에도 containerd를 자동 시작한다.

### 발생한 오류 1: containerd 설정 경로 없음

Master에서 처음 설정할 때 다음 오류가 발생했다.

```text
cp: cannot stat '/etc/containerd/config.toml': No such file or directory
tee: /etc/containerd/config.toml: No such file or directory
sed: can't read /etc/containerd/config.toml: No such file or directory
```

containerd 패키지는 설치됐지만 `/etc/containerd` 디렉터리와 `config.toml`이 자동 생성되지 않은 것이 원인이었다. 따라서 백업할 기존 설정도 없었다. `sudo mkdir -p /etc/containerd`로 경로를 생성한 후 기본 설정을 다시 생성해 해결했다.

### 발생한 오류 2: Ubuntu 명령이 macOS에서 실행됨

Worker1으로 이동하는 과정에서 SSH 접속이 완료되기 전에 설치 명령 묶음을 붙여 넣어 다음 오류가 발생했다.

```text
sudo: apt: command not found
zsh: command not found: containerd
sudo: systemctl: command not found
```

프롬프트가 macOS의 zsh였기 때문에 Ubuntu 명령인 `apt`, `containerd`, `systemctl`을 찾을 수 없었다. 이 과정에서 macOS에 `/etc/containerd/config.toml` 0바이트 파일과 디렉터리가 생성됐고, 정확한 대상을 확인한 후 둘 모두 삭제했다. SSH 접속 명령과 원격 설치 명령을 분리하고 `k8sadmin@k8s-worker1` 프롬프트에서 다시 실행해 해결했다.

### 통합 검증

세 노드에서 다음 명령으로 버전, 서비스 상태, cgroup 설정과 CRI 플러그인을 확인했다.

```bash
containerd --version
systemctl is-active containerd
systemctl is-enabled containerd
grep 'SystemdCgroup = true' /etc/containerd/config.toml
sudo ctr plugins ls | grep -E 'cri|runtime'
```

| 항목 | `k8s-master` | `k8s-worker1` | `k8s-worker2` |
|---|---|---|---|
| containerd 버전 | `2.2.1` | `2.2.1` | `2.2.1` |
| 서비스 실행 | `active` | `active` | `active` |
| 부팅 자동 시작 | `enabled` | `enabled` | `enabled` |
| cgroup | `SystemdCgroup = true` | `SystemdCgroup = true` | `SystemdCgroup = true` |
| 아키텍처 | `linux/arm64/v8` | `linux/arm64/v8` | `linux/arm64/v8` |
| CRI images/runtime | `ok` | `ok` | `ok` |

세 노드 모두에서 같은 버전과 cgroup 방식을 사용하고, Kubernetes가 사용할 CRI 플러그인이 ARM64 환경에서 정상 로드된 것을 확인했다.

## Kubernetes 노드 도구 설치

### 구성요소의 역할

공식 Kubernetes 1.37 패키지 저장소를 등록하고 세 노드에 동일하게 다음 도구를 설치했다.

- `kubeadm`: Control Plane을 초기화하고 Worker를 클러스터에 참여시키는 bootstrap 도구
- `kubelet`: 각 노드에서 Pod와 Container의 실행 상태를 관리하는 상주 에이전트
- `kubectl`: Kubernetes API Server에 명령을 보내는 관리 클라이언트

`kubeadm`은 `kubelet`과 `kubectl`을 자동으로 설치하지 않으므로 세 패키지를 명시적으로 설치했다.

### 공식 저장소 등록과 설치

먼저 HTTPS 저장소와 서명 키를 처리할 패키지를 준비했다.

```bash
sudo apt-get update
sudo apt-get install -y apt-transport-https ca-certificates curl gpg
sudo mkdir -p -m 755 /etc/apt/keyrings
```

Kubernetes 1.37 저장소의 공개 서명 키를 등록했다. 이 키는 받은 패키지가 예상한 저장소에서 배포된 것인지 검증하는 데 사용된다.

```bash
curl -fsSL https://pkgs.k8s.io/core:/stable:/v1.37/deb/Release.key \
  | sudo gpg --dearmor -o /etc/apt/keyrings/kubernetes-apt-keyring.gpg
```

전용 Kubernetes 1.37 apt 저장소를 등록했다.

```bash
echo 'deb [signed-by=/etc/apt/keyrings/kubernetes-apt-keyring.gpg] https://pkgs.k8s.io/core:/stable:/v1.37/deb/ /' \
  | sudo tee /etc/apt/sources.list.d/kubernetes.list
```

이후 세 도구를 설치하고 일반 OS 업데이트로 인한 의도하지 않은 Kubernetes 버전 변경을 방지하기 위해 hold를 설정했다.

```bash
sudo apt-get update
sudo apt-get install -y kubelet kubeadm kubectl
sudo apt-mark hold kubelet kubeadm kubectl
```

세 노드에서 `kubelet set on hold`, `kubeadm set on hold`, `kubectl set on hold`가 출력되어 패키지 설치와 버전 고정을 확인했다. 현재는 `kubeadm init` 전이므로 kubelet이 클러스터 구성을 기다리며 정상 상태를 유지하지 못할 수 있다. 이는 현재 단계에서 설치 실패를 의미하지 않는다.

## Kubernetes Control Plane 초기화

`k8s-master`에서 다음 설정으로 Control Plane을 초기화했다.

```bash
sudo kubeadm init \
  --apiserver-advertise-address=192.168.64.8 \
  --pod-network-cidr=10.244.0.0/16 \
  --cri-socket=unix:///run/containerd/containerd.sock
```

- `--apiserver-advertise-address`: Worker 노드가 접속할 고정된 API Server 주소
- `--pod-network-cidr`: Flannel과 일치시킬 Pod 전용 주소 범위
- `--cri-socket`: Pod 컨테이너를 실행할 containerd의 CRI 소켓

초기화 과정에서 Kubernetes `v1.37.0`을 사용해 인증서와 kubeconfig를 생성하고, etcd와 API Server, Controller Manager, Scheduler를 static Pod로 구성했다. 또한 CoreDNS와 kube-proxy를 추가했다.

다음 결과로 초기화 성공을 확인했다.

```text
kubelet is healthy
kube-controller-manager is healthy
kube-scheduler is healthy
kube-apiserver is healthy
Your Kubernetes control-plane has initialized successfully!
```

Worker 가입용 bootstrap token은 만료되는 인증 정보이므로 저장소 문서에 기록하지 않는다. 필요할 때 Master에서 새 가입 명령을 생성한다.

## kubectl 및 Flannel CNI 구성

일반 사용자 `k8sadmin`이 관리자 kubeconfig를 사용하도록 설정했다. `/etc/kubernetes/admin.conf`는 클러스터 관리자 인증 정보를 포함하므로 Git에 커밋하거나 외부에 공유하지 않는다.

```bash
mkdir -p $HOME/.kube
sudo cp /etc/kubernetes/admin.conf $HOME/.kube/config
sudo chown $(id -u):$(id -g) $HOME/.kube/config
```

Pod 네트워크에는 ARM64를 지원하고 구성이 단순한 Flannel `v0.28.8`을 선택했다. 현재 프로젝트 단계에서는 NetworkPolicy보다 기본적인 노드 간 Pod 통신을 명확히 이해하는 것을 우선한다. Flannel의 기본 Pod 대역과 일치하도록 Control Plane 초기화 시 `10.244.0.0/16`을 지정했다.

```bash
kubectl apply -f https://github.com/flannel-io/flannel/releases/download/v0.28.8/kube-flannel.yml
```

Namespace, ServiceAccount, RBAC, ConfigMap과 `kube-flannel-ds` DaemonSet이 생성됐다. DaemonSet은 클러스터에 참여한 모든 노드에서 Flannel Pod를 하나씩 실행해 노드 간 Pod 네트워크를 구성한다.

## Worker 노드 가입과 클러스터 통합 검증

Master에서 임시 bootstrap token과 CA 인증서 해시가 포함된 가입 명령을 생성하고, `k8s-worker1`과 `k8s-worker2`에서 각각 `sudo kubeadm join`을 실행했다. 두 노드 모두 kubelet 상태 확인과 TLS bootstrap을 완료하고 `This node has joined the cluster`를 출력했다. 실제 token 값은 인증 정보이므로 문서에 기록하지 않는다.

Control Plane에서 다음 명령으로 전체 상태를 검증했다.

```bash
kubectl get nodes -o wide
kubectl get pods -A -o wide
kubectl cluster-info
```

| 노드 | 역할 | 상태 | Kubernetes | 내부 IP | Runtime |
|---|---|---|---|---|---|
| `k8s-master` | control-plane | `Ready` | `v1.37.0` | `192.168.64.8` | `containerd://2.2.1` |
| `k8s-worker1` | worker | `Ready` | `v1.37.0` | `192.168.64.9` | `containerd://2.2.1` |
| `k8s-worker2` | worker | `Ready` | `v1.37.0` | `192.168.64.10` | `containerd://2.2.1` |

세 노드는 Ubuntu 24.04.5 LTS ARM64와 같은 Kubernetes/containerd 버전을 사용한다. 각 노드의 Flannel 및 kube-proxy Pod가 `1/1 Running`이며, 두 CoreDNS Pod와 etcd, API Server, Controller Manager, Scheduler도 모두 `1/1 Running`, 재시작 횟수 0으로 확인됐다.

```text
Kubernetes control plane is running at https://192.168.64.8:6443
CoreDNS is running through the kube-dns service proxy
```

따라서 현재 클러스터는 노드 등록, Control Plane, CNI 네트워크, DNS와 기본 Service 네트워킹까지 정상 동작한다.

## MacBook Docker 빌드 환경

Kubernetes 노드의 containerd는 배포된 이미지를 실행하는 런타임으로 사용하고, MacBook의 Docker Desktop은 애플리케이션 이미지를 만드는 빌드 환경으로 분리했다. Docker Desktop `4.92.0`을 Homebrew로 설치하고, UTM VM 세 대와 동시에 사용할 때의 메모리 압박을 줄이기 위해 Docker VM 메모리를 4GB로 제한했다. Docker Desktop 자체 Kubernetes 기능은 kubeadm 클러스터와의 혼동 및 자원 중복을 피하기 위해 활성화하지 않았다.

```bash
brew install --cask docker-desktop
open -a Docker
docker run --rm hello-world
```

`hello-world` 실행 결과 Docker client가 daemon에 연결했고, Docker Hub에서 Apple Silicon용 `arm64v8` 이미지를 내려받아 컨테이너를 실행했다. `Hello from Docker!` 출력으로 이미지 pull, 컨테이너 생성, ARM64 실행과 출력 전달 경로를 확인했다. `--rm` 옵션으로 종료된 테스트 컨테이너는 자동 삭제됐다.

## 운영 실험용 Spring Boot 애플리케이션

Spring Initializr로 Java 17, Gradle, Spring Boot `4.1.1` 기반 프로젝트를 `app/`에 생성했다. 의존성은 HTTP API용 Spring Web MVC, 상태 확인용 Actuator, 지표 노출용 Micrometer Prometheus Registry만 사용했다.

애플리케이션은 다음 운영 실험 endpoint를 제공한다.

| Endpoint | 정상 동작 | 운영 실험 목적 |
|---|---|---|
| `/health` | HTTP 200, 상태·버전·hostname 반환 | 기본 상태 확인 |
| `/api/test` | HTTP 200 | 정상 트래픽 생성 |
| `/api/slow` | 약 2초 후 HTTP 200 | latency 증가와 경고 로그 실험 |
| `/api/error` | HTTP 500 | error rate 증가와 오류 로그 실험 |
| `/api/version` | HTTP 200, 버전·hostname 반환 | RollingUpdate와 replica 응답 확인 |
| `/actuator/health` | HTTP 200, `UP` | Kubernetes readiness/liveness 기반 상태 확인 |
| `/actuator/prometheus` | Prometheus text format | 요청 및 JVM 지표 수집 |

Gradle 테스트는 `BUILD SUCCESSFUL`로 완료됐다. 로컬 실행 후 실제 HTTP 요청으로 다음 결과를 측정했다.

```text
/health           HTTP 200
/api/test         HTTP 200
/api/slow         HTTP 200, 2.011031 seconds
/api/error        HTTP 500 (intentional)
/api/version      HTTP 200, v1
/actuator/health  HTTP 200, UP, liveness/readiness groups
```

Prometheus endpoint에서는 `http_server_requests_seconds`와 `jvm_memory_committed_bytes` 지표를 확인했다. `/api/slow` 호출 시 `Artificial latency requested: 2000 ms` WARN 로그가, `/api/error` 호출 시 `Artificial server error requested` ERROR 로그가 생성됐다. 따라서 이후 latency/error 메트릭과 애플리케이션 로그를 시간 기준으로 연관 분석할 수 있다.

## ARM64 애플리케이션 이미지와 컨테이너 검증

다단계 Dockerfile을 사용해 JDK builder 단계에서 Gradle bootJar를 생성하고, 최종 단계에는 JRE와 실행 JAR만 포함했다. 최종 프로세스는 root 대신 UID/GID `10001`의 `app` 사용자로 실행한다. `.dockerignore`로 로컬 build, Gradle cache, Git 및 IDE 파일이 build context에 포함되지 않게 했다.

```bash
docker build --platform linux/arm64 -t monitoring-app:v1 .
```

빌드는 17개 단계 모두 성공했으며 이미지 이름은 `monitoring-app:v1`이다. 검사 결과 플랫폼은 `linux/arm64`, content size는 약 113MB였다.

```bash
docker run -d --rm \
  --name monitoring-app-v1 \
  -p 8080:8080 \
  -e APP_VERSION=v1 \
  monitoring-app:v1
```

컨테이너는 `0.0.0.0:8080 → 8080/tcp`로 실행됐고 `docker exec ... id` 결과 `uid=10001(app) gid=10001(app)`을 확인했다. `/health`와 `/api/version` 응답에는 로컬 프로세스가 아닌 실제 컨테이너 ID가 hostname으로 반환되고 `APP_VERSION=v1`이 적용됐다.

```text
/health      HTTP 200, status=UP, version=v1
/api/version HTTP 200, version=v1
/api/slow    HTTP 200, 2.013611 seconds
/api/error   HTTP 500 (intentional)
```

컨테이너의 Prometheus 지표에는 `/api/error`가 `outcome="SERVER_ERROR", status="500"`으로, `/api/slow`가 성공 요청으로 집계됐다. 따라서 동일 이미지를 Kubernetes에 배포한 후에도 error rate와 latency를 수치로 관찰할 수 있다.

## Docker Hub Registry 게시

Docker Desktop 웹 로그인과 CLI 인증은 별도였기 때문에 첫 push에서 `insufficient_scope: authorization failed`가 발생했다. `docker login`의 브라우저 기반 일회용 device code 인증으로 CLI 권한을 연결한 후 push를 재실행해 해결했다. 비밀번호나 token은 명령, 문서 및 저장소에 기록하지 않았다.

```bash
docker tag monitoring-app:v1 dltjddn0924/monitoring-app:v1
docker login
docker push dltjddn0924/monitoring-app:v1
```

게시된 이미지:

```text
docker.io/dltjddn0924/monitoring-app:v1
platform: linux/arm64
status: active
size: 112,775,607 bytes
digest: sha256:79e1f8f994ceae4ba9028795067b86d5e3c5a5dfc3c4fd18e4a956f495385fb7
```

Docker Hub 공개 API에서 별도 Registry 인증 없이 태그 정보가 조회되는 것을 확인했다. 따라서 Kubernetes Worker의 containerd가 `imagePullSecret` 없이 이미지를 받을 수 있다. 각 릴리스는 기존 태그를 덮어쓰지 않고 이후 `v2`처럼 새 태그를 사용한다.

## Kubernetes 애플리케이션 배포와 고가용성 배치

`application` Namespace에 replicas 2의 Deployment와 NodePort Service를 배포했다. RollingUpdate는 `maxUnavailable: 0`, `maxSurge: 1`로 설정했으며 readiness/liveness probe, CPU·메모리 request/limit, 비root 보안 설정을 적용했다.

첫 배포에서는 이미지가 정상 pull됐지만 다음 오류로 컨테이너 생성이 차단됐다.

```text
container has runAsNonRoot and image has non-numeric user (app),
cannot verify user is non-root
```

Docker 이미지의 `app` 사용자는 실제 UID/GID 10001이지만 Kubernetes가 문자열 사용자 이름만으로 비root 여부를 정적으로 확인할 수 없었던 것이 원인이었다. Pod security context에 `runAsUser: 10001`, `runAsGroup: 10001`을 명시해 해결했으며 rollout이 성공했다.

이후 두 Pod가 모두 `k8s-worker1`에 배치되는 것을 발견했다. replicas 2만으로는 노드 장애 고가용성이 보장되지 않으며, 기존 `preferred` pod anti-affinity는 강제 조건이 아니었다. 다음 topology spread 정책으로 두 hostname 장애 도메인의 균등 배치를 필수 조건으로 만들었다.

```yaml
topologySpreadConstraints:
  - maxSkew: 1
    minDomains: 2
    topologyKey: kubernetes.io/hostname
    whenUnsatisfiable: DoNotSchedule
    nodeAffinityPolicy: Honor
    nodeTaintsPolicy: Honor
    matchLabelKeys:
      - pod-template-hash
```

처음에는 `matchLabelKeys` 없이 적용했기 때문에 롤링 업데이트 중 이전 ReplicaSet의 Pod도 분산 계산에 포함됐다. 새 Pod 두 개가 worker2에 배치된 뒤 이전 worker1 Pod가 제거되면서 최종 상태가 다시 한 노드에 몰렸다. topology spread는 스케줄링 시점에만 판단하고 이미 실행 중인 Pod를 사후 재배치하지 않기 때문이다. `pod-template-hash`를 기준에 추가해 같은 rollout revision의 Pod끼리 분산을 계산하도록 수정했다.

계획된 `drain` 같은 자발적 중단 중 최소 한 개의 replica를 유지하도록 `minAvailable: 1` PodDisruptionBudget도 추가했다. PDB는 갑작스러운 VM 장애를 방지하는 기능이 아니며 자발적 eviction을 제한한다.

정책 적용 직후 rollout이 timeout됐다. 스케줄러 이벤트는 topology spread 불일치와 untolerated taint를 보고했고, 노드 상태에서 `k8s-worker2 NotReady`를 확인했다. master에서 worker2로 ping한 결과 `Destination Host Unreachable`과 100% 손실이 발생했다. UTM에서 worker2가 꺼진 것이 아니라 `일시 중지됨` 상태임을 확인해 VM을 재개했다.

복구 후 검증 결과:

```text
Mac → 192.168.64.10 ping: 3/3 성공, 0% 손실
192.168.64.10:22: SSH 연결 성공
192.168.64.10:10250: kubelet 연결 성공
NodePort /api/version: HTTP 성공
10회 요청: 성공 10, 실패 0
monitoring-app-b9568c8bf-tj5fz: 6회
monitoring-app-b9568c8bf-2b47j: 4회
```

이 10회 결과는 두 replica가 실제 트래픽을 처리한다는 기능 검증이며, 표본이 작으므로 50:50 분배나 공정성을 주장하는 자료로 사용하지 않는다.

`matchLabelKeys` 적용 후 rollout은 성공했고 Kubernetes에서 다음 최종 배치를 직접 확인했다.

```text
monitoring-app-7fc5857cd9-r9ngz  1/1 Running  10.244.1.6  k8s-worker1
monitoring-app-7fc5857cd9-dgrt4  1/1 Running  10.244.2.4  k8s-worker2
```

두 Pod가 같은 ReplicaSet hash를 사용하면서 서로 다른 Worker에 배치되어 단일 Worker 장애에 대비한 애플리케이션 replica 분산 조건을 충족했다.

EndpointSlice에서도 Service의 실제 트래픽 대상과 readiness를 확인했다.

```text
10.244.1.6  Ready=true  Pod/monitoring-app-7fc5857cd9-r9ngz  k8s-worker1
10.244.2.4  Ready=true  Pod/monitoring-app-7fc5857cd9-dgrt4  k8s-worker2
Port: 8080/TCP
Events: none
```

따라서 Service는 서로 다른 Worker에서 실행 중인 준비 완료 Pod 두 개를 backend endpoint로 사용한다.

### 정상 상태 수동 트래픽 분배 테스트

MacBook을 외부 클라이언트로 사용해 NodePort `http://192.168.64.8:30080/api/version`에 0.2초 간격으로 20회 요청했다. 각 응답의 hostname, HTTP status, total latency를 기록했다.

```text
Total Requests: 20
Successful Requests: 20
Failed Requests: 0
Success Rate: 100%

monitoring-app-7fc5857cd9-r9ngz (worker1): 13
monitoring-app-7fc5857cd9-dgrt4 (worker2): 7

Average Latency: 15.071 ms
p95 Latency (nearest-rank): 38.696 ms
Maximum Latency: 41.804 ms
```

두 replica가 모두 요청을 처리했고 모든 응답은 HTTP 200이었다. 이 결과는 정상 트래픽 경로와 다중 Endpoint 사용을 확인한 소규모 기능 테스트다. 20회 표본의 13:7 결과만으로 50:50 분배, 공정성 또는 Kubernetes의 고정 분배 알고리즘을 주장하지 않는다.

### Python 정상 상태 기준선 테스트

수동으로 이해한 절차를 `automation/service_test.py`로 자동화했다. 이 스크립트는 각 요청의 시간, HTTP 상태, latency, 성공 여부, hostname, version, 오류를 기록하고 전체 성공률, Pod별 처리 횟수, 평균·nearest-rank p95·최대 latency를 계산한다. 외부 패키지 없이 Python 표준 라이브러리만 사용한다.

```bash
python3 automation/service_test.py \
  --url http://192.168.64.8:30080/api/version \
  --requests 100 \
  --interval 0.05 \
  --timeout 3 \
  --output docs/results/normal-traffic-2026-09-22.csv
```

실제 측정 결과:

```text
Total Requests: 100
Successful Requests: 100
Failed Requests: 0
Success Rate: 100.00%

monitoring-app-7fc5857cd9-dgrt4 (worker2): 48
monitoring-app-7fc5857cd9-r9ngz (worker1): 52

Average Latency: 11.574 ms
p95 Latency: 16.770 ms
Maximum Latency: 45.881 ms
```

CSV는 header 1행과 요청 증거 100행, 총 101행으로 저장됐다. 연결 실패 경로도 별도로 실행해 스크립트가 중단되지 않고 실패 요청 수, 0% 성공률, 오류와 latency를 요약하는 것을 확인했다. 52:48은 이번 실행에서 관측한 값이며 항상 정확한 50:50 분배를 보장한다는 의미가 아니다.

## Pod 장애와 Kubernetes 자가 복구 실험

`AGENTS.md` 24번 Pod Failure 시나리오 중 Kubernetes 자가 복구와 서비스 가용성 측정 단계를 수행했다. Prometheus와 Alertmanager는 아직 구축하지 않았으므로 감지·경보 단계까지 완료했다고 보지 않는다.

MacBook에서 다음 테스트를 실행하고, 실행 중 worker1의 Pod 하나만 의도적으로 삭제했다.

```bash
python3 automation/service_test.py \
  --url http://192.168.64.8:30080/api/version \
  --requests 1800 \
  --interval 0.2 \
  --timeout 2 \
  --progress-every 50 \
  --output docs/results/pod-failure-2026-09-22.csv

kubectl delete pod monitoring-app-7fc5857cd9-r9ngz -n application
```

Deployment는 원하는 replica 수 2와 실제 replica 수 1의 차이를 감지하고 `monitoring-app-7fc5857cd9-2mwfd`를 생성했다. 새 Pod는 `k8s-worker1`에 배치됐고 기존 Pod는 `k8s-worker2`에서 계속 실행됐다. 두 Pod 모두 readiness probe를 통과해 EndpointSlice에 `ready=true`로 등록됐다.

```text
10.244.2.4 ready=true node=k8s-worker2 pod=monitoring-app-7fc5857cd9-dgrt4
10.244.1.7 ready=true node=k8s-worker1 pod=monitoring-app-7fc5857cd9-2mwfd
```

서비스 측정 결과:

```text
Total Requests:      1800
Successful Requests: 1799
Failed Requests:     1
Success Rate:        99.94%
Average Latency:     11.268 ms
p95 Latency:         17.500 ms
Maximum Latency:     390.664 ms
```

실패 요청은 `2026-09-22T16:38:20.727+09:00`에 `Connection refused`로 기록됐다. 바로 다음 요청은 `16:38:20.966`에 기존 worker2 Pod에서 HTTP 200을 받았고, 새 worker1 Pod는 `16:38:33.112`부터 응답했다. 따라서 서비스가 대부분 유지되고 Kubernetes 자가 복구가 동작한 것은 확인됐지만, 측정된 실패가 있으므로 이번 결과를 무중단이라고 주장하지 않는다.

Pod 삭제 직후 Service/Endpoint 전환 과정과 연결 실패의 관련성은 가능한 원인일 뿐 아직 확인된 사실이 아니다. 정확한 원인을 좁히려면 재실험 시 Kubernetes Events, EndpointSlice 변화 시각, kube-proxy 로그와 요청 시각을 함께 수집해야 한다. 상세 기록은 `docs/incidents/pod-failure.md`에 남겼다.

Kubernetes Events에서는 기존 Pod의 `Killing`, ReplicaSet의 `SuccessfulCreate`, 새 Pod의 `Scheduled`, `Pulled`, `Created`, `Started`를 확인했다. worker1에는 v1 이미지가 이미 존재해 Registry 재다운로드 없이 캐시된 이미지를 사용했다.

## v1에서 v2로 RollingUpdate 실험

`AGENTS.md` 12번 Zero-Downtime Deployment Experiment를 수행했다. 동일한 최소 애플리케이션을 ARM64 `v2` 이미지로 빌드해 Docker Hub에 게시하고, Deployment의 image와 `APP_VERSION`을 `v2`로 변경했다.

```text
v2 registry digest:
sha256:9c1a9745ca0fc9afc1a55d17b16df9014d932a9bd4a74503efb1a49c78706248
```

배포 전부터 배포 후까지 0.2초 간격으로 1,800건을 요청했다. Kubernetes Events에서는 새 ReplicaSet을 0에서 1로 확장하고 첫 v2 Pod가 시작된 후 기존 ReplicaSet을 2에서 1로 축소하는 과정, 두 번째 v2 Pod를 생성한 후 기존 ReplicaSet을 1에서 0으로 축소하는 순차 교체를 확인했다. 최종 v2 Pod는 worker1과 worker2에 한 개씩 배치됐다.

```text
Total Requests:      1800
Successful Requests: 1798
Failed Requests:     2
Success Rate:        99.89%
Average Latency:     13.684 ms
p95 Latency:         18.627 ms
Maximum Latency:     2003.028 ms
```

첫 v2 응답은 요청 236(`16:59:39.000`)이었고 바로 다음 요청 237이 timeout됐다. 마지막 v1 응답은 요청 298(`16:59:54.137`)이었고 요청 303에서 두 번째 timeout이 발생했다. 요청 304부터 1,800까지는 모두 성공했다. 따라서 RollingUpdate와 최종 v2 전환은 성공했지만 측정된 실패가 있어 이번 배포를 무중단이라고 판정하지 않는다.

두 timeout이 교체 구간과 겹친 것은 관측된 사실이다. 다만 Endpoint 변경과 kube-proxy 규칙 전파 사이의 지연이 원인이라는 설명은 아직 가설이다. 재실험에서는 EndpointSlice watch, 정확한 Kubernetes Events 시각과 kube-proxy 로그를 요청 로그와 함께 수집해야 한다. 상세 내용은 `docs/rolling-update.md`에 기록했다.

## RollingUpdate 종료 동작 개선 재실험

첫 배포에서 발생한 두 timeout이 모두 기존 Pod 종료 시점과 가까웠다. 종료 중인 Pod로의 트래픽 전달 가능성을 줄이기 위해 Deployment에 `preStop` 5초 대기와 `terminationGracePeriodSeconds: 30`을 추가했다. `preStop`은 컨테이너 종료 신호 전에 실행되며, 이 대기 시간 동안 Endpoint 제거와 각 노드의 네트워크 규칙 갱신이 진행될 수 있다.

설정을 포함한 Pod 2개가 준비된 후 `kubectl rollout restart`로 동일한 종료·교체 경로를 재실행하면서 0.2초 간격으로 1,800건을 측정했다.

```text
Total Requests:      1800
Successful Requests: 1800
Failed Requests:     0
Success Rate:        100.00%
Average Latency:     12.171 ms
p95 Latency:         18.930 ms
Maximum Latency:     99.385 ms
```

기존 revision Pod가 226건, 새 revision Pod가 1,574건을 처리했으며 교체 구간을 포함한 모든 요청이 성공했다. 따라서 이번 조건에서는 무중단 RollingUpdate가 측정으로 확인됐다. 첫 실험의 성공률 99.89%와 비교하면 실패는 2건에서 0건으로 감소했다.

이 결과는 `preStop` 대기가 도움이 됐다는 가설을 지지하지만 첫 timeout의 원인을 확정하거나 모든 배포의 무중단을 보장하지는 않는다. 다음 실제 버전 변경 시에도 같은 설정과 측정을 반복해 재현성을 확인한다. 상세 결과와 해석 경계는 `docs/rolling-update.md`, 원본 요청 기록은 `docs/results/rolling-restart-prestop5-2026-09-22.csv`에 보존했다.

## Zabbix 기반 모니터링 시작

Mac Docker Desktop에 Zabbix 7.0 LTS Server, Web, PostgreSQL을 분리된 컨테이너로 구성했다. Web은 `127.0.0.1:8081`에만 공개하고 PostgreSQL은 내부 네트워크로 제한했다. 실제 DB 비밀번호는 Git에서 제외되는 `.env`에 저장했다.

세 Ubuntu VM에 ARM64용 Zabbix Agent 2를 설치했다. Master와 Worker 1은 `7.0.30`, Worker 2는 설치 시점의 최신 패치인 `7.0.31`이며 모두 같은 `7.0 LTS` 계열이다. Server 컨테이너에서 들어오는 요청의 실제 출발지가 `192.168.64.1`임을 Agent 거부 로그로 확인한 후 해당 주소만 허용했다.

Zabbix Web에 `k8s-master`, `k8s-worker1`, `k8s-worker2`를 `Linux servers` 그룹과 `Linux by Zabbix agent` 템플릿으로 등록했다. Agent interface는 각각 `192.168.64.8:10050`, `.9:10050`, `.10:10050`이다. 세 Host 모두 Zabbix DB에서 Agent availability `1`, interface error 없음, `agent.ping=1`을 확인했다. 상세 구성과 오류 분석은 `docs/monitoring.md`에 기록했다.

## 현재 완료 상태

- 세 VM의 hostname 고유성 확인
- 세 VM의 machine-id 고유성 확인
- 세 VM의 SSH 호스트 키 고유성 확인
- 세 VM의 IPv4 주소 충돌 없음
- MAC 기반 DHCP 주소 예약 및 재부팅 검증 완료
- MacBook → VM SSH 확인
- VM → VM 통신 확인
- VM → 인터넷 통신 확인
- DNS 확인
- 세 노드의 `/etc/hosts` 이름 매핑 및 백업 완료
- 세 노드 간 호스트명 기반 통신 0% 손실 확인
- 세 노드의 swap 비활성화 및 설정 백업 완료
- 세 노드 재부팅 후 swap `0B` 영구 적용 검증 완료
- 세 노드의 `overlay`, `br_netfilter` 커널 모듈 로드 완료
- 세 노드의 bridge netfilter와 IPv4 forwarding 즉시 적용 확인
- 커널 모듈과 sysctl 재부팅 영구 설정 파일 생성 완료
- 세 노드의 ARM64 containerd 패키지 설치 완료
- 세 노드의 containerd `SystemdCgroup = true` 설정 적용
- containerd 재시작과 부팅 시 자동 시작 등록 명령 완료
- 세 노드 containerd 2.2.1 `active/enabled` 검증 완료
- 세 노드 ARM64 CRI images/runtime 플러그인 `ok` 검증 완료
- macOS에 잘못 생성된 0바이트 containerd 설정 파일과 빈 디렉터리 정리 완료
- 세 노드에 공식 Kubernetes 1.37 apt 저장소 등록 완료
- 세 노드에 `kubelet`, `kubeadm`, `kubectl` 설치 완료
- 세 Kubernetes 패키지의 apt hold 설정 완료
- `k8s-master`에 Kubernetes `v1.37.0` Control Plane 초기화 완료
- API Server, etcd, Controller Manager, Scheduler 정상 상태 확인
- 일반 사용자 `k8sadmin`용 kubectl 관리자 설정 완료
- Flannel `v0.28.8` CNI 리소스 생성 완료
- `k8s-worker1`, `k8s-worker2` TLS bootstrap 및 클러스터 가입 완료
- 세 노드 `Ready`, 모든 Kubernetes 시스템 Pod `Running` 확인
- Kubernetes API Server 및 CoreDNS 접근 정보 확인
- MacBook에 Docker Desktop `4.92.0` 설치 및 메모리 4GB 제한
- Docker 공식 `arm64v8` hello-world 컨테이너 실행 검증 완료
- Spring Boot `4.1.1` 운영 실험용 애플리케이션 생성 및 Gradle 테스트 완료
- 정상·지연·오류·버전·health endpoint 실제 HTTP 응답 검증 완료
- Prometheus HTTP/JVM 지표와 WARN/ERROR 애플리케이션 로그 생성 확인
- `monitoring-app:v1` 다단계 ARM64 컨테이너 이미지 빌드 완료
- 이미지 content size 약 113MB, 컨테이너 비root UID/GID 10001 검증
- 컨테이너 포트·환경변수·HTTP 응답·Prometheus 지표 통합 검증 완료
- Docker Hub CLI device-code 인증 완료
- 공개 ARM64 이미지 `dltjddn0924/monitoring-app:v1` 게시 및 digest 확인
- Kubernetes Namespace, Deployment, NodePort Service 배포 완료
- 비root UID/GID 명시로 `CreateContainerConfigError` 해결
- topology spread 기반 2개 hostname 장애 도메인 분산 정책 적용
- `pod-template-hash` 기준으로 rollout revision별 분산 정책 보정
- `minAvailable: 1` PodDisruptionBudget 적용
- UTM에서 일시 중지된 worker2 원인 식별 및 VM 재개
- worker2 네트워크, SSH, kubelet 포트 복구 확인
- NodePort 요청 10/10 성공 및 두 application replica의 실제 응답 확인
- 새 ReplicaSet Pod를 worker1과 worker2에 한 개씩 분산 배치 확인
- 정상 상태 수동 요청 20/20 성공 및 두 replica의 트래픽 처리 확인
- Python 서비스 테스트 자동화 및 정상 상태 100/100 성공 기준선 저장
- 통제된 Pod 삭제와 Deployment의 자동 대체 Pod 생성 확인
- 대체 Pod의 readiness 통과와 worker1/worker2 분산 배치 복구 확인
- Pod 장애 중 1,800건 요청 측정 및 CSV 증거 저장
- Pod 장애 측정 결과 1,799건 성공, 1건 실패, 성공률 99.94% 확인
- Kubernetes Events로 대체 Pod 생성·배치·컨테이너 시작 과정 확인
- ARM64 `monitoring-app:v2` 이미지 빌드 및 Docker Hub 게시
- RollingUpdate로 v1에서 v2로 순차 교체 및 두 Worker 분산 배치 확인
- RollingUpdate 중 1,800건 측정 결과 1,798건 성공, 2건 timeout 확인
- 실패가 측정돼 이번 실행을 무중단으로 판정하지 않음
- Deployment에 종료 전 `preStop` 5초와 30초 종료 유예 시간 적용
- 개선 후 rolling restart 중 1,800건 요청 전부 성공, 성공률 100% 확인
- 해당 재실험 조건에서 무중단 RollingUpdate 성공 판정 및 CSV 증거 저장
- Mac Docker Desktop에 Zabbix 7.0.30 Server, Web, PostgreSQL 구성
- PostgreSQL 영구 볼륨·내부 네트워크와 Zabbix Web localhost 전용 노출 적용
- 세 Ubuntu VM에 ARM64 Zabbix Agent 2 설치 및 자동 시작 설정
- Agent 접근제어 오류의 실제 출발지 `192.168.64.1` 확인 및 최소 허용 설정
- Zabbix에 Master·Worker 1·Worker 2 Host, Linux 템플릿, Agent interface 등록
- 세 Host 모두 Agent availability `1`과 `agent.ping=1` 실제 수집·DB 저장 검증 완료
- 세 Host의 CPU·사용 가능 메모리·루트 디스크 사용률·기본 인터페이스 수신량 실제 이력 확인
- 기본 Linux Trigger의 임계값·지속 시간 검토 및 프로젝트 전용 ICMP·kubelet·containerd 경보 설계
- `Infra Ops Lab Linux Services` Template과 ICMP·kubelet·containerd Item 생성
- 프로젝트 Template을 세 Kubernetes Host에 추가 연결하고 9개 최신값 정상 수집 확인
- 잘못 지정한 ICMP Item Type을 DB 검증으로 발견하고 Simple check로 수정
- ICMP 3분, kubelet 2분, containerd 2분 지속 조건의 프로젝트 전용 Trigger 3개 생성
- 세 Trigger가 Master와 두 Worker에 상속되고 모두 High·Enabled·현재 OK임을 DB에서 검증
- `k8s-worker1` kubelet 중단 후 2분 지속 조건이 충족된 `18:32:23`에 Zabbix High Problem 발생 확인
- kubelet 장애 중 HTTP 100회 모두 성공해 서비스 가용성 유지 확인
- kubelet 복구 후 `18:35:23`에 Zabbix Resolved Event와 두 Pod의 트래픽 처리 복구 확인
- 장애 중·복구 후 서비스 측정 CSV 증거 저장
- Prometheus `v3.14.0`과 kube-state-metrics `v2.20.0` ARM64 이미지 manifest 확인
- Kubernetes API·kubelet·cAdvisor·resource·kube-state-metrics·Spring Boot 수집용 Prometheus Kustomize 구성 생성
- Prometheus/KSM 리소스 제한, 3일·2GB 보존 정책과 NodePort `30090` 구성
- Kustomize 렌더링, Server-side dry-run과 Prometheus `promtool` 설정 문법 검사 완료
- Prometheus와 kube-state-metrics 실제 배포 및 Pod Ready 확인
- API Server·kubelet·cAdvisor·resource·kube-state-metrics·애플리케이션 등 14개 Target 모두 UP 확인
- 세 Node Ready, 애플리케이션 Pod Running, Deployment desired/available 2/2 PromQL 검증
- HTTP p95 계산용 histogram과 SLO bucket을 추가한 ARM64 `monitoring-app:v3` 이미지 게시
- v2 → v3 RollingUpdate 중 600건 요청 전부 성공, 성공률 100% 및 CSV 증거 저장
- 두 v3 Pod의 metric 수집과 정상·지연·오류 endpoint 구분 확인
- `/api/slow` p95 약 2.14초와 의도적 HTTP 오류율 약 4.83% PromQL 검증
- Grafana `13.2.2` ARM64 Kubernetes Deployment와 NodePort `30030` 구성
- Prometheus datasource와 `Infra Ops Lab Overview` 대시보드 파일 기반 자동 프로비저닝
- Grafana Pod Ready, database `ok`, datasource health `OK`, dashboard 자동 생성 검증
- Grafana 검증 중 kube-state-metrics의 잘못된 `/livez` telemetry port 설정으로 인한 CrashLoopBackOff 발견
- Pod 종료 상태·직전 로그·Event를 통해 liveness probe HTTP 404를 직접 원인으로 확인
- kube-state-metrics liveness를 main metrics port 8080으로 수정하고 Target `UP=1` 복구
- Grafana 경유 Node Ready `3`, 애플리케이션 available replica `2` 검증
- Grafana CPU·메모리 패널을 현재 Running Pod 상태와 결합해 종료된 v2 Pod 시계열 제외
- 최종 화면에서 Node 3, Pod 2, replica 2/2, restart 0과 현재 v3 Pod 2개 확인
- Alertmanager `v0.34.1` ARM64 이미지와 Kubernetes Deployment·NodePort `30093` 구성
- Kubernetes·애플리케이션 Prometheus alert rule 6개 작성 및 promtool 문법 검사 통과
- Alertmanager route와 local receiver amtool 검사 및 Kubernetes 배포 완료
- Prometheus에서 active Alertmanager endpoint 발견, 규칙 6개 모두 health `ok`·정상 상태 `inactive` 확인
- 비파괴 합성 INFO 경보의 Alertmanager active 수신과 resolved 제거 검증

## 다음 단계

Alertmanager 내부 전달과 경보 규칙 6개 로딩을 완료했다. 외부 알림은 사용자의 범위 결정에 따라 제외했으며, Loki·Alloy도 배포와 로그 조회를 검증했다. Application Latency 통합 실험은 Prometheus Pending/Firing, Alertmanager active/해제, Loki 로그, HTTP 영향 측정까지 완료했다. Worker1 CPU 과부하 실험은 Zabbix 90%·5분 Problem/Resolved와 2,100건 HTTP 서비스 연속성까지 완료했다. 다음 완료 순서는 Pod·Worker 장애 통합 실험이다. 각 실험은 `docs/runbook.md` 절차와 `automation/incident_collector.py`로 증거를 남긴다.
