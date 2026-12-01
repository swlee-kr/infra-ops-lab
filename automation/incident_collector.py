#!/usr/bin/env python3
"""Collect read-only incident evidence from Kubernetes and monitoring APIs."""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect a normalized, read-only incident context JSON file."
    )
    parser.add_argument("--scenario", required=True, help="short incident scenario name")
    parser.add_argument("--affected-host", default="unknown")
    parser.add_argument("--prometheus-url", default="http://192.168.64.8:30090")
    parser.add_argument("--alertmanager-url", default="http://192.168.64.8:30093")
    parser.add_argument("--service-url", default="http://192.168.64.8:30080/api/test")
    parser.add_argument("--loki-url", default="", help="optional Loki base URL")
    parser.add_argument(
        "--kubectl-ssh",
        default="",
        metavar="USER@HOST",
        help="run kubectl read-only commands through this SSH target",
    )
    parser.add_argument(
        "--ssh-key",
        type=Path,
        help="optional SSH private key used with --kubectl-ssh",
    )
    parser.add_argument(
        "--service-host-header",
        default="",
        help="optional HTTP Host header for an Ingress service probe",
    )
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def run_command(
    command: list[str],
    ssh_target: str = "",
    ssh_key: Path | None = None,
) -> dict[str, Any]:
    executed_command = command
    if ssh_target:
        executed_command = ["ssh"]
        if ssh_key:
            executed_command.extend(["-i", str(ssh_key)])
        executed_command.extend(
            [
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=5",
                ssh_target,
                shlex.join(command),
            ]
        )
    try:
        result = subprocess.run(
            executed_command,
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return {
            "command": executed_command,
            "exit_code": result.returncode,
            "stdout": result.stdout.strip(),
            "stderr": result.stderr.strip(),
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "command": executed_command,
            "exit_code": None,
            "stdout": "",
            "stderr": f"{type(exc).__name__}: {exc}",
        }


def request_json(url: str, host_header: str = "") -> dict[str, Any]:
    headers = {"User-Agent": "infra-ops-incident-collector/1.0"}
    if host_header:
        headers["Host"] = host_header
    request = Request(url, headers=headers)
    try:
        opener = build_opener(ProxyHandler({}))
        with opener.open(request, timeout=8) as response:
            body = response.read().decode("utf-8")
            return {"ok": True, "status": response.status, "data": json.loads(body)}
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def prometheus_query(base_url: str, query: str) -> dict[str, Any]:
    return request_json(f"{base_url.rstrip('/')}/api/v1/query?{urlencode({'query': query})}")


def collect(args: argparse.Namespace) -> dict[str, Any]:
    timestamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    commands = {
        "nodes": run_command(
            ["kubectl", "get", "nodes", "-o", "wide"],
            args.kubectl_ssh,
            args.ssh_key,
        ),
        "application_pods": run_command(
            ["kubectl", "get", "pods", "-n", "application", "-o", "wide"],
            args.kubectl_ssh,
            args.ssh_key,
        ),
        "application_deployment": run_command(
            ["kubectl", "get", "deployment", "monitoring-app", "-n", "application", "-o", "yaml"],
            args.kubectl_ssh,
            args.ssh_key,
        ),
        "monitoring_pods": run_command(
            ["kubectl", "get", "pods", "-n", "monitoring", "-o", "wide"],
            args.kubectl_ssh,
            args.ssh_key,
        ),
        "warning_events": run_command(
            [
                "kubectl",
                "get",
                "events",
                "--all-namespaces",
                "--field-selector",
                "type=Warning",
                "--sort-by=.metadata.creationTimestamp",
            ],
            args.kubectl_ssh,
            args.ssh_key,
        ),
    }

    prometheus = {
        "targets_up": prometheus_query(args.prometheus_url, "up"),
        "node_ready": prometheus_query(
            args.prometheus_url,
            'kube_node_status_condition{condition="Ready",status="true"}',
        ),
        "available_replicas": prometheus_query(
            args.prometheus_url,
            'kube_deployment_status_replicas_available{namespace="application",deployment="monitoring-app"}',
        ),
        "pod_restarts": prometheus_query(
            args.prometheus_url,
            'kube_pod_container_status_restarts_total{namespace="application"}',
        ),
        "active_prometheus_alerts": request_json(
            f"{args.prometheus_url.rstrip('/')}/api/v1/alerts"
        ),
    }

    data: dict[str, Any] = {
        "schema_version": 1,
        "collected_at": timestamp,
        "scenario": args.scenario,
        "affected_host": args.affected_host,
        "safety": {
            "mode": "read-only",
            "note": "No remediation or infrastructure-changing command was executed.",
        },
        "kubernetes": commands,
        "prometheus": prometheus,
        "alertmanager": request_json(
            f"{args.alertmanager_url.rstrip('/')}/api/v2/alerts?active=true&silenced=false&inhibited=false"
        ),
        "service_probe": request_json(args.service_url, args.service_host_header),
    }

    if args.loki_url:
        data["loki"] = request_json(
            f"{args.loki_url.rstrip('/')}/loki/api/v1/query_range?"
            + urlencode({"query": '{namespace="application"}', "limit": 100, "direction": "backward"})
        )
    else:
        data["loki"] = {
            "ok": False,
            "error": "Loki URL was not provided; log evidence was not collected.",
        }
    return data


def main() -> int:
    args = parse_args()
    data = collect(args)
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    output = args.output or Path("docs/results") / f"incident-context-{args.scenario}-{stamp}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
