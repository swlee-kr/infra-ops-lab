#!/usr/bin/env python3
"""Ask OpenAI for advisory incident analysis without executing remediation."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ANALYSIS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "incident_summary": {"type": "string"},
        "observed_facts": {"type": "array", "items": {"type": "string"}},
        "service_impact": {"type": "string"},
        "possible_causes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "cause": {"type": "string"},
                    "supporting_evidence": {"type": "string"},
                    "missing_evidence": {"type": "string"},
                },
                "required": ["cause", "supporting_evidence", "missing_evidence"],
                "additionalProperties": False,
            },
        },
        "recommended_checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "order": {"type": "integer"},
                    "check": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["order", "check", "reason"],
                "additionalProperties": False,
            },
        },
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "safety_note": {"type": "string"},
    },
    "required": [
        "incident_summary",
        "observed_facts",
        "service_impact",
        "possible_causes",
        "recommended_checks",
        "confidence",
        "safety_note",
    ],
    "additionalProperties": False,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate advisory-only analysis from incident collector JSON."
    )
    parser.add_argument("context", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-6.2-astra"))
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate and print request metadata without calling the API",
    )
    return parser.parse_args()


def build_payload(context: dict[str, Any], model: str) -> dict[str, Any]:
    compact_context = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    if len(compact_context) > 60_000:
        compact_context = compact_context[:60_000] + "\n[TRUNCATED BY CLIENT]"

    instructions = (
        "You are an infrastructure incident analysis assistant. "
        "Use only the supplied evidence. Separate observed facts from possible causes. "
        "If evidence is missing, say so explicitly. Recommend read-only diagnostic checks first. "
        "Never claim that a hypothesis is a fact. Never instruct or perform automatic remediation, "
        "resource deletion, restart, reboot, drain, reset, or configuration change. "
        "Answer in Korean and follow the requested JSON schema."
    )
    return {
        "model": model,
        "instructions": instructions,
        "input": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": "다음 사고 증거를 분석하세요.\n\n" + compact_context,
                    }
                ],
            }
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "incident_analysis",
                "strict": True,
                "schema": ANALYSIS_SCHEMA,
            },
            "verbosity": "low",
        },
        "store": False,
    }


def extract_output_text(response: dict[str, Any]) -> str:
    direct = response.get("output_text")
    if isinstance(direct, str) and direct:
        return direct

    for item in response.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "output_text" and isinstance(content.get("text"), str):
                return content["text"]
    raise ValueError("Responses API result did not contain output text")


def call_api(payload: dict[str, Any], api_key: str) -> dict[str, Any]:
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "infra-ops-genai-analyzer/1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=90) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OpenAI API HTTP {exc.code}: {body[:1000]}") from exc
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"OpenAI API request failed: {type(exc).__name__}: {exc}") from exc


def main() -> int:
    args = parse_args()
    context = json.loads(args.context.read_text(encoding="utf-8"))
    payload = build_payload(context, args.model)

    if args.dry_run:
        print(f"model={args.model}")
        print(f"context={args.context}")
        print(f"payload_bytes={len(json.dumps(payload).encode('utf-8'))}")
        print("mode=advisory-only, store=false, structured-output=true")
        return 0

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit(
            "OPENAI_API_KEY가 없습니다. 키를 파일이나 저장소에 쓰지 말고 현재 셸 환경변수로만 설정하세요."
        )

    response = call_api(payload, api_key)
    analysis = json.loads(extract_output_text(response))
    output = args.output or args.context.with_suffix(".analysis.json")
    output.write_text(json.dumps(analysis, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
