#!/usr/bin/env python3
"""Measure HTTP availability, latency, and per-Pod request distribution."""

from __future__ import annotations

import argparse
import csv
import json
import math
import time
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


@dataclass(frozen=True)
class RequestResult:
    request_number: int
    timestamp: str
    status: int | None
    latency_ms: float
    success: bool
    hostname: str
    version: str
    error: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Continuously request an HTTP endpoint and summarize availability, "
            "latency, and response hostname distribution."
        )
    )
    parser.add_argument("--url", required=True, help="HTTP endpoint to test")
    parser.add_argument(
        "--requests",
        type=positive_int,
        default=100,
        help="number of requests to send (default: 100)",
    )
    parser.add_argument(
        "--interval",
        type=non_negative_float,
        default=0.1,
        help="seconds to wait between requests (default: 0.1)",
    )
    parser.add_argument(
        "--timeout",
        type=positive_float,
        default=3.0,
        help="per-request timeout in seconds (default: 3.0)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="optional CSV path for per-request evidence",
    )
    parser.add_argument(
        "--host-header",
        help="optional HTTP Host header for Ingress routing",
    )
    parser.add_argument(
        "--progress-every",
        type=positive_int,
        default=1,
        help="print every Nth successful request; failures are always printed (default: 1)",
    )
    return parser.parse_args()


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return parsed


def positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return parsed


def non_negative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be 0 or greater")
    return parsed


def parse_json_fields(body: bytes) -> tuple[str, str]:
    try:
        payload: Any = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return "", ""

    if not isinstance(payload, dict):
        return "", ""

    hostname = payload.get("hostname", "")
    version = payload.get("version", "")
    return str(hostname), str(version)


def send_request(
    url: str,
    timeout: float,
    request_number: int,
    host_header: str | None = None,
) -> RequestResult:
    timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
    started_at = time.perf_counter()
    status: int | None = None
    hostname = ""
    version = ""
    error = ""

    try:
        headers = {"User-Agent": "infra-ops-service-test/1.0"}
        if host_header:
            headers["Host"] = host_header
        request = Request(url, headers=headers)
        # Lab addresses must be tested directly instead of through an OS proxy.
        opener = build_opener(ProxyHandler({}))
        with opener.open(request, timeout=timeout) as response:
            status = response.status
            hostname, version = parse_json_fields(response.read())
    except HTTPError as exc:
        status = exc.code
        error = f"HTTPError: {exc.reason}"
    except URLError as exc:
        error = f"URLError: {exc.reason}"
    except TimeoutError:
        error = "TimeoutError"
    except OSError as exc:
        error = f"OSError: {exc}"

    latency_ms = (time.perf_counter() - started_at) * 1000
    success = status is not None and 200 <= status < 300

    return RequestResult(
        request_number=request_number,
        timestamp=timestamp,
        status=status,
        latency_ms=latency_ms,
        success=success,
        hostname=hostname,
        version=version,
        error=error,
    )


def nearest_rank_percentile(values: list[float], percentile: float) -> float:
    if not values:
        raise ValueError("percentile requires at least one value")
    ordered = sorted(values)
    rank = max(1, math.ceil((percentile / 100) * len(ordered)))
    return ordered[rank - 1]


def print_result(result: RequestResult, total: int) -> None:
    status = str(result.status) if result.status is not None else "ERROR"
    details = (
        f"[{result.request_number:04d}/{total:04d}] "
        f"status={status} latency={result.latency_ms:.3f}ms"
    )
    if result.hostname:
        details += f" hostname={result.hostname}"
    if result.version:
        details += f" version={result.version}"
    if result.error:
        details += f" error={result.error}"
    print(details, flush=True)


def write_csv(path: Path, results: list[RequestResult]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(asdict(results[0]).keys())
    with path.open("w", encoding="utf-8", newline="") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=fieldnames)
        writer.writeheader()
        for result in results:
            writer.writerow(asdict(result))


def print_summary(results: list[RequestResult]) -> None:
    total = len(results)
    successful = sum(result.success for result in results)
    failed = total - successful
    success_rate = (successful / total) * 100
    latencies = [result.latency_ms for result in results]
    pod_counts = Counter(
        result.hostname for result in results if result.success and result.hostname
    )

    print("\n=== Service Test Summary ===")
    print(f"Total Requests:      {total}")
    print(f"Successful Requests: {successful}")
    print(f"Failed Requests:     {failed}")
    print(f"Success Rate:        {success_rate:.2f}%")
    print(f"Average Latency:     {sum(latencies) / total:.3f} ms")
    print(f"p95 Latency:         {nearest_rank_percentile(latencies, 95):.3f} ms")
    print(f"Maximum Latency:     {max(latencies):.3f} ms")
    print("Pod Request Counts:")
    if pod_counts:
        for hostname, count in sorted(pod_counts.items()):
            print(f"  {hostname}: {count}")
    else:
        print("  No hostname values were observed.")


def main() -> int:
    args = parse_args()
    results: list[RequestResult] = []

    print(f"Target URL: {args.url}")
    if args.host_header:
        print(f"Host Header: {args.host_header}")
    print(f"Requests:   {args.requests}")
    print(f"Interval:   {args.interval}s")
    print(f"Timeout:    {args.timeout}s\n")

    try:
        for request_number in range(1, args.requests + 1):
            result = send_request(
                args.url,
                args.timeout,
                request_number,
                args.host_header,
            )
            results.append(result)
            should_print = (
                not result.success
                or request_number == 1
                or request_number == args.requests
                or request_number % args.progress_every == 0
            )
            if should_print:
                print_result(result, args.requests)
            if request_number < args.requests and args.interval:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nTest interrupted; summarizing collected results.")

    if not results:
        print("No requests were completed.")
        return 1

    print_summary(results)

    if args.output:
        write_csv(args.output, results)
        print(f"CSV Evidence:        {args.output}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
