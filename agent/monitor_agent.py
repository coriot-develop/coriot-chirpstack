#!/usr/bin/env python3
"""Active, read-only checks for a local ChirpStack deployment."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = os.environ.get(
    "COMPOSE_FILE", str(ROOT / "chirpstack-LSCR" / "docker-compose.yml")
)
OUTPUT_FILE = Path(
    os.environ.get("AGENT_OUTPUT", str(ROOT / "logs" / "agent" / "health.jsonl"))
)
INTERVAL_SECONDS = int(os.environ.get("AGENT_INTERVAL_SECONDS", "60"))


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def result(status: str, **details: Any) -> dict[str, Any]:
    return {"status": status, **details}


def run(command: list[str], timeout: int = 10) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(
            command,
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        return completed.returncode, completed.stdout.strip(), completed.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except OSError as exc:
        return 127, "", str(exc)


def http_check(name: str, url: str, timeout: int = 5) -> tuple[str, dict[str, Any]]:
    started = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            body = response.read(256)
            elapsed_ms = round((time.monotonic() - started) * 1000, 2)
            status = "ok" if 200 <= response.status < 400 else "fail"
            return name, result(
                status,
                url=url,
                http_status=response.status,
                latency_ms=elapsed_ms,
                response_bytes=len(body),
            )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return name, result(
            "fail",
            url=url,
            latency_ms=round((time.monotonic() - started) * 1000, 2),
            error=str(exc),
        )


def tcp_check(name: str, host: str, port: int, timeout: int = 3) -> tuple[str, dict[str, Any]]:
    started = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return name, result(
                "ok",
                host=host,
                port=port,
                latency_ms=round((time.monotonic() - started) * 1000, 2),
            )
    except OSError as exc:
        return name, result(
            "fail",
            host=host,
            port=port,
            latency_ms=round((time.monotonic() - started) * 1000, 2),
            error=str(exc),
        )


def host_resources() -> dict[str, Any]:
    disk = shutil.disk_usage(ROOT)
    disk_percent = round((disk.used / disk.total) * 100, 2)
    memory_available_percent = None
    try:
        memory = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, value = line.split(":", 1)
            memory[key] = int(value.strip().split()[0])
        memory_available_percent = round(
            memory["MemAvailable"] / memory["MemTotal"] * 100, 2
        )
    except (OSError, KeyError, ValueError):
        pass

    warnings = []
    if disk_percent >= 85:
        warnings.append("disk_usage_high")
    if memory_available_percent is not None and memory_available_percent < 10:
        warnings.append("memory_available_low")
    return result(
        "warning" if warnings else "ok",
        disk_usage_percent=disk_percent,
        memory_available_percent=memory_available_percent,
        load_average=list(os.getloadavg()),
        warnings=warnings,
    )


def compose_exec(service: str, command: list[str], timeout: int = 10) -> tuple[str, dict[str, Any]]:
    code, stdout, stderr = run(
        ["docker", "compose", "-f", COMPOSE_FILE, "exec", "-T", service, *command],
        timeout,
    )
    return service, result(
        "ok" if code == 0 else "fail",
        command=command,
        exit_code=code,
        output=stdout[-500:],
        error=stderr[-500:] if code else "",
    )


def docker_state() -> dict[str, Any]:
    code, stdout, stderr = run(
        ["docker", "compose", "-f", COMPOSE_FILE, "ps", "-q"], timeout=10
    )
    if code != 0:
        return result("fail", error=stderr[-500:], exit_code=code)

    containers: list[dict[str, Any]] = []
    for container_id in stdout.splitlines():
        code, inspect, error = run(
            [
                "docker",
                "inspect",
                "--format",
                "{{json .}}",
                container_id,
            ],
            timeout=10,
        )
        if code != 0:
            containers.append({"id": container_id, "status": "fail", "error": error})
            continue
        try:
            data = json.loads(inspect)
            state = data.get("State", {})
            health = state.get("Health", {})
            containers.append(
                {
                    "name": data.get("Name", "").lstrip("/"),
                    "status": state.get("Status"),
                    "health": health.get("Status", "none"),
                    "restart_count": data.get("RestartCount", 0),
                    "oom_killed": state.get("OOMKilled", False),
                    "exit_code": state.get("ExitCode"),
                }
            )
        except json.JSONDecodeError as exc:
            containers.append({"id": container_id, "status": "fail", "error": str(exc)})

    failed = [
        c
        for c in containers
        if c.get("status") != "running" or c.get("health") == "unhealthy"
    ]
    return result("fail" if failed else "ok", containers=containers)


def prometheus_query(query: str) -> tuple[str, dict[str, Any]]:
    url = "http://127.0.0.1:9090/api/v1/query?query=" + urllib.parse.quote(query)
    name, check = http_check("prometheus_query", url)
    if check["status"] != "ok":
        return name, check
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            payload = json.loads(response.read())
        values = payload.get("data", {}).get("result", [])
        return name, result("ok", query=query, values=values)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return name, result("fail", query=query, error=str(exc))


def collect() -> dict[str, Any]:
    checks: dict[str, Any] = {}
    for name, url in [
        ("chirpstack_health", "http://127.0.0.1:8070/health"),
        ("chirpstack_ui", "http://127.0.0.1:8080/"),
        ("rest_api", "http://127.0.0.1:8090/"),
        ("prometheus_ready", "http://127.0.0.1:9090/-/ready"),
        ("grafana_health", "http://127.0.0.1:3000/api/health"),
    ]:
        check_name, check = http_check(name, url)
        checks[check_name] = check

    for service, command in [
        ("postgres", ["pg_isready", "-U", "postgres", "-d", "postgres"]),
        ("redis", ["redis-cli", "ping"]),
        ("mosquitto", ["mosquitto_pub", "-h", "localhost", "-p", "1883", "-t", "healthcheck/agent", "-n", "-q", "0"]),
    ]:
        check_name, check = compose_exec(service, command)
        checks[f"{check_name}_active"] = check

    check_name, check = tcp_check("basics_station_tcp", "127.0.0.1", 3001)
    checks[check_name] = check
    checks["host_resources"] = host_resources()

    checks["docker"] = docker_state()

    target_name, target = prometheus_query('up{job="chirpstack"}')
    checks[target_name] = target
    _, uplinks = prometheus_query('increase(uplink_count_total[5m])')
    checks["recent_uplinks"] = uplinks
    _, gateway_events = prometheus_query(
        'increase(gateway_backend_mqtt_events_total{event="stats"}[5m])'
    )
    checks["recent_gateway_stats"] = gateway_events

    failures = []
    warnings = []
    for name, check in checks.items():
        if check.get("status") == "fail":
            failures.append(name)
        elif check.get("status") == "warning":
            warnings.append(name)
    overall = "critical" if failures else "degraded" if warnings else "ok"
    return {
        "observed_at": now_iso(),
        "agent": "chirpstack-active-monitor",
        "server": os.environ.get("AGENT_SERVER_ID", os.uname().nodename),
        "status": overall,
        "failed_checks": failures,
        "warning_checks": warnings,
        "checks": checks,
    }


def write_report(report: dict[str, Any]) -> None:
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="run one check and exit")
    args = parser.parse_args()

    while True:
        report = collect()
        write_report(report)
        print(json.dumps(report, ensure_ascii=False), flush=True)
        if args.once:
            return 0 if report["status"] == "ok" else 1
        time.sleep(INTERVAL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
