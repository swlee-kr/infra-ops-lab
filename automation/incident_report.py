#!/usr/bin/env python3
"""Create a twelve-section incident report draft from collector evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


SECTIONS = [
    "Normal State",
    "Failure Injection",
    "Detection",
    "Alert",
    "Service Impact",
    "Investigation",
    "Evidence",
    "Root Cause",
    "Remediation",
    "Recovery",
    "Verification",
    "Lessons Learned",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render an incident context JSON as Markdown.")
    parser.add_argument("context", type=Path)
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def command_fact(entry: dict[str, Any]) -> str:
    command = " ".join(entry.get("command", []))
    code = entry.get("exit_code")
    return f"- `{command}` → exit code `{code}`"


def render(data: dict[str, Any], context_path: Path) -> str:
    scenario = data.get("scenario", "unknown")
    host = data.get("affected_host", "unknown")
    collected_at = data.get("collected_at", "unknown")
    commands = data.get("kubernetes", {})

    evidence_lines = [
        f"- 수집 시각: `{collected_at}`",
        f"- 영향 대상: `{host}`",
        f"- 원본 증거: `{context_path}`",
    ]
    evidence_lines.extend(command_fact(item) for item in commands.values())

    contents = {
        "Normal State": "정상 기준선의 Node, Pod, 복제본, HTTP 성공률을 시험 전 증거로 추가한다.",
        "Failure Injection": "대상·명령·예상 영향·복구 명령을 실제 실행 기록으로 추가한다.",
        "Detection": "Zabbix Problem과 Prometheus Alert의 최초 발생 시각을 추가한다.",
        "Alert": "Prometheus Pending/Firing과 Alertmanager active 상태의 시각·경보명을 추가한다.",
        "Service Impact": "`service_test.py` CSV에서 요청 수, 성공률, 평균·p95·최대 지연을 추가한다.",
        "Investigation": "수집된 Kubernetes 상태와 이벤트를 근거로 실패 계층을 좁힌다.",
        "Evidence": "\n".join(evidence_lines),
        "Root Cause": "아직 확정하지 않음. 관측 사실과 가능한 원인을 분리해 기록한다.",
        "Remediation": "운영자가 실제로 실행한 복구 조치만 기록한다.",
        "Recovery": "Node Ready, 복제본 2/2, Zabbix Available, 경보 해제 시각을 추가한다.",
        "Verification": "복구 후 HTTP 재시험 결과와 Alertmanager active 목록에서 해제된 시각을 추가한다.",
        "Lessons Learned": "탐지 지연, 서비스 영향, 개선할 임계값·배치·Runbook을 정리한다.",
    }

    lines = [
        f"# Incident: {scenario}",
        "",
        f"- Collected: `{collected_at}`",
        f"- Affected host: `{host}`",
        "- Status: `DRAFT — 실제 시험 증거로 보완 필요`",
        "",
        "> 이 초안은 수집 데이터로 구조만 만들며, 확인되지 않은 원인을 사실로 단정하지 않는다.",
        "",
    ]
    for index, section in enumerate(SECTIONS, start=1):
        lines.extend([f"## {index}. {section}", "", contents[section], ""])
    return "\n".join(lines)


def main() -> int:
    args = parse_args()
    data = json.loads(args.context.read_text(encoding="utf-8"))
    output = args.output or Path("docs/incidents") / f"{data.get('scenario', 'incident')}.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(data, args.context), encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
