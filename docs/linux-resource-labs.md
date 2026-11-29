# Linux Resource Investigation Labs

이 문서는 Linux 운영 면접과 장애 조사에 필요한 CPU, 메모리, 디스크 확인 절차를 안전한 범위에서 반복하기 위한 실습 기록이다. 원칙은 `부하 전 기준선 -> 통제된 부하 -> 원인 프로세스 확인 -> 정리 -> 회복 검증`이다.

> 실습 대상은 worker VM 한 대다. Control Plane에서는 부하를 만들지 않는다.

## 1. 공통 기준선

```bash
hostname
uptime
free -h
df -h /
ps -eo pid,comm,%cpu,%mem --sort=-%cpu | head
ss -lntp
```

- `uptime`: 1·5·15분 load average와 가동 시간
- `free -h`: 사용 중·available·swap 메모리
- `df -h`: 파일시스템 전체 사용량
- `ps`: 어떤 프로세스가 자원을 사용 중인지 식별
- `ss`: 어떤 프로세스가 어느 TCP port를 열었는지 확인

## 2. CPU Load

프로젝트의 실제 통합 시험은 [CPU 과부하 사고 기록](incidents/cpu-overload.md)에 보존한다.

```bash
./scripts/cpu-stress.sh 390
```

관찰:

```bash
uptime
top -o %CPU
ps -eo pid,ppid,comm,%cpu,%mem --sort=-%cpu | head
```

왜 확인하는가:

- CPU 사용률만으로는 원인을 알 수 없으므로 PID와 command를 함께 찾는다.
- load average는 실행 중이거나 실행을 기다리는 작업의 압력을 보여 준다.
- 부하 제거 후에도 load average는 이동 평균이라 즉시 0으로 내려가지 않는다.

## 3. Memory Pressure

512 MiB만 120초 동안 점유한다. VM의 available memory가 1 GiB 미만이면 실행하지 않는다.

```bash
free -h
python3 -c 'import time; block=bytearray(512*1024*1024); block[::4096]=b"x"*(len(block[::4096])); time.sleep(120)'
```

다른 SSH 창에서 관찰:

```bash
watch -n 2 free -h
ps -eo pid,comm,rss,%mem --sort=-rss | head
vmstat 1
```

왜 확인하는가:

- `used`만 보지 않고 `available`을 봐야 실제 추가 할당 여유를 판단할 수 있다.
- RSS는 프로세스가 실제 RAM에 올려 둔 메모리 크기다.
- `vmstat`의 `si/so`는 swap in/out을 보여 주며 지속적인 swap은 성능 저하 신호다.

정리와 검증:

```bash
pkill -f 'time.sleep\(120\)'
free -h
```

정상 종료됐다면 `pkill`은 필요 없다. 메모리는 프로세스 종료와 함께 OS에 반환된다.

## 4. Disk Usage

루트 파일시스템 여유가 2 GiB 이상일 때 512 MiB 임시 파일을 만든다.

```bash
df -h /
fallocate -l 512M /tmp/infra-ops-disk-lab.bin
ls -lh /tmp/infra-ops-disk-lab.bin
du -h /tmp/infra-ops-disk-lab.bin
df -h /
```

`df`와 `du`의 차이:

- `df`: 파일시스템 전체에서 사용된 block을 확인한다.
- `du`: 특정 경로가 차지하는 block을 확인한다.
- 삭제된 파일을 프로세스가 계속 열고 있으면 `du`에서는 사라져도 `df` 공간은 반환되지 않을 수 있다. 이때 `lsof +L1`로 확인한다.

정리와 검증:

```bash
rm /tmp/infra-ops-disk-lab.bin
df -h /
```

대상은 실습용 단일 파일로 제한하며 wildcard나 재귀 삭제를 사용하지 않는다.

## 5. Operational Interpretation

| 증상 | 1차 확인 | 원인 좁히기 | 복구 후 검증 |
|---|---|---|---|
| CPU 높음 | `uptime`, `top` | `ps`로 PID·command 확인 | 부하 프로세스 종료, CPU·HTTP 정상화 |
| 메모리 부족 | `free -h` | RSS 상위 프로세스, swap 확인 | available 회복, OOM log 확인 |
| 디스크 부족 | `df -h` | `du`, `find`, `lsof +L1` | 파일 정리 후 `df`, 서비스 write 확인 |

운영에서는 숫자 하나만 보고 재시작하지 않는다. 자원을 많이 쓰는 프로세스가 정상 업무인지 비정상 상태인지, 서비스 영향이 있는지, 다시 발생할 조건이 무엇인지까지 확인한다.
