#!/usr/bin/env python3
"""Persistente FCntUp auditor for the local ChirpStack MQTT integration."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = os.environ.get(
    "COMPOSE_FILE", str(ROOT / "chirpstack-LSCR" / "docker-compose.yml")
)
OUTPUT_DIR = Path(os.environ.get("UPLINK_AUDIT_DIR", str(ROOT / "logs" / "uplinks")))
STATE_FILE = Path(
    os.environ.get("UPLINK_STATE_FILE", str(OUTPUT_DIR / "state.json"))
)
MQTT_TOPIC = os.environ.get(
    "UPLINK_MQTT_TOPIC", "application/+/device/+/event/up"
)
RECONNECT_SECONDS = int(os.environ.get("UPLINK_RECONNECT_SECONDS", "5"))

stop_requested = False


def handle_signal(_signum: int, _frame: Any) -> None:
    global stop_requested
    stop_requested = True


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def log_path() -> Path:
    return OUTPUT_DIR / f"uplinks-{datetime.now(timezone.utc):%Y-%m-%d}.jsonl"


def load_state() -> dict[str, dict[str, Any]]:
    try:
        with STATE_FILE.open(encoding="utf-8") as handle:
            state = json.load(handle)
        return state if isinstance(state, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        print(f"No se pudo leer {STATE_FILE}: {exc}", file=sys.stderr)
        return {}


def save_state(state: dict[str, dict[str, Any]]) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    temporary = STATE_FILE.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(temporary, STATE_FILE)


def classify(dev_eui: str, f_cnt: int, state: dict[str, dict[str, Any]]) -> tuple[str, int | None]:
    previous = state.get(dev_eui, {}).get("f_cnt")
    if previous is None:
        return "FIRST", None
    delta = f_cnt - int(previous)
    if delta == 0:
        return "DUPLICATE", delta
    if delta == 1:
        return "OK", delta
    if delta > 1:
        return "GAP", delta
    return "RESET_OR_REWIND", delta


def process_message(payload: str, state: dict[str, dict[str, Any]], output: Path) -> bool:
    try:
        message = json.loads(payload)
        device_info = message["deviceInfo"]
        dev_eui = str(device_info["devEui"])
        f_cnt = int(message["fCnt"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"Mensaje uplink inválido: {exc}", file=sys.stderr)
        return False

    status, delta = classify(dev_eui, f_cnt, state)
    device_name = str(device_info.get("deviceName") or "dispositivo sin nombre")
    application_name = str(device_info.get("applicationName") or "aplicación sin nombre")
    gateways = [item.get("gatewayId", "") for item in message.get("rxInfo", [])]
    record = {
        "observed_at": now_iso(),
        "event_time": message.get("time"),
        "dev_eui": dev_eui,
        "device_name": device_name,
        "application_name": application_name,
        "f_cnt": f_cnt,
        "previous_f_cnt": state.get(dev_eui, {}).get("f_cnt"),
        "delta": delta,
        "status": status,
        "gateway_ids": gateways,
        "deduplication_id": message.get("deduplicationId"),
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")

    state[dev_eui] = {
        "f_cnt": f_cnt,
        "device_name": device_name,
        "application_name": application_name,
        "last_event_time": message.get("time"),
        "last_observed_at": record["observed_at"],
        "last_status": status,
    }
    save_state(state)
    print(json.dumps(record, ensure_ascii=False), flush=True)
    return True


def subscriber_command() -> list[str]:
    return [
        "docker",
        "compose",
        "-f",
        COMPOSE_FILE,
        "exec",
        "-T",
        "mosquitto",
        "mosquitto_sub",
        "-h",
        "localhost",
        "-p",
        "1883",
        "-q",
        "1",
        "-F",
        "%p",
        "-t",
        MQTT_TOPIC,
    ]


def run(once: bool) -> int:
    state = load_state()
    print(f"Escuchando {MQTT_TOPIC}; estado: {STATE_FILE}", flush=True)

    while not stop_requested:
        output = log_path()
        try:
            process = subprocess.Popen(
                subscriber_command(),
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            print(f"No se pudo iniciar mosquitto_sub: {exc}", file=sys.stderr)
            if once:
                return 1
            time.sleep(RECONNECT_SECONDS)
            continue

        assert process.stdout is not None
        for line in process.stdout:
            if stop_requested:
                process.terminate()
                break
            if process_message(line.strip(), state, output) and once:
                process.terminate()
                return 0

        process.wait(timeout=10)
        if once:
            return 1
        if not stop_requested:
            print(
                f"mosquitto_sub terminó; reconectando en {RECONNECT_SECONDS}s",
                file=sys.stderr,
            )
            time.sleep(RECONNECT_SECONDS)

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--once", action="store_true", help="procesar el siguiente uplink y salir"
    )
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    return run(args.once)


if __name__ == "__main__":
    sys.exit(main())
