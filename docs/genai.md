# GenAI 장애 분석 보조

## 역할과 안전 경계

`automation/genai_analyzer.py`는 `incident_collector.py`가 만든 증거 JSON을 OpenAI Responses API에 보내 구조화된 분석을 받는다. 모델의 역할은 분석 보조이며 운영자가 승인하지 않은 인프라 변경을 실행하지 않는다.

출력은 다음을 분리한다.

```text
Observed Facts
Possible Causes
Missing Evidence
Recommended Checks
```

프롬프트와 JSON Schema 모두 다음 작업을 금지한다.

- Pod 또는 Node 삭제
- drain, reset, rollout restart
- systemd 서비스 재시작
- VM 종료·재부팅
- 설정 변경과 자동 복구

`store: false`로 요청하며, 전체 로그를 무제한 전송하지 않고 수집기가 정리한 사고 문맥을 최대 60,000자로 제한한다. 운영 데이터에 개인정보나 Secret이 포함되지 않았는지 전송 전에 사람이 확인해야 한다.

## 사용 순서

먼저 API 호출 없이 요청 형식과 모델을 확인한다.

```bash
python3 automation/genai_analyzer.py \
  docs/results/incident-context-worker-failure-YYYYMMDD-HHMMSS.json \
  --dry-run
```

API 키는 저장소나 `.env`에 쓰지 않고 현재 터미널 세션에만 주입한다. 키 문자열을 문서, 화면 캡처, 채팅에 남기지 않는다.

```bash
export OPENAI_API_KEY='직접_발급한_키'
export OPENAI_MODEL='gpt-6.2-astra'
python3 automation/genai_analyzer.py \
  docs/results/incident-context-worker-failure-YYYYMMDD-HHMMSS.json
unset OPENAI_API_KEY
```

사용 계정에서 기본 모델을 사용할 수 없다면 `OPENAI_MODEL`만 계정에서 접근 가능한 Structured Outputs 지원 모델로 바꾼다. 모델의 분석은 증거가 아니며, `kubectl`, Zabbix, Prometheus, Loki, HTTP 시험 결과와 대조한 뒤 사고 보고서에 반영한다.

## 공식 근거

- OpenAI Responses API: <https://developers.openai.com/api/reference/resources/responses/methods/create>
- Structured Outputs: <https://developers.openai.com/api/docs/guides/structured-outputs>
