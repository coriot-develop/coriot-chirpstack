#!/usr/bin/env python3
"""Scheduled read-only Telegram summary for the local ChirpStack monitor."""

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
API = f"https://api.telegram.org/bot{TOKEN}"
CHAT_IDS = [item.strip() for item in os.getenv("TELEGRAM_CHAT_IDS_ADMIN", "").split(",") if item.strip()]
MONITOR_URL = os.getenv("LLM_MONITOR_URL", "http://127.0.0.1:8787").rstrip("/")
TIMEZONE = ZoneInfo(os.getenv("TELEGRAM_REPORT_TIMEZONE", "America/Bogota"))
REPORT_TIMES = {item.strip() for item in os.getenv("TELEGRAM_REPORT_TIMES", "08:00,13:00,20:00").split(",") if item.strip()}
ROOT = Path(__file__).resolve().parents[1]
UPLINK_DIR = ROOT / "logs/uplinks"
REPORT_DIR = ROOT / "logs/reports"


def get_context() -> dict:
    request = urllib.request.Request(f"{MONITOR_URL}/context", method="GET")
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def send_message(chat_id: str, text: str) -> None:
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    request = urllib.request.Request(f"{API}/sendMessage", data=data, method="POST")
    with urllib.request.urlopen(request, timeout=30):
        pass


def save_report(message: str, now: datetime) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"report-{now:%Y-%m-%d-%H-%M}.txt"
    path.write_text(message, encoding="utf-8")


def uplink_summary(now: datetime) -> dict[str, int]:
    path = UPLINK_DIR / f"uplinks-{now:%Y-%m-%d}.jsonl"
    rows = []
    if path.is_file():
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return {
        "total": len(rows),
        "devices": len({row.get("dev_eui") for row in rows if row.get("dev_eui")}),
        "ok": sum(row.get("status") == "OK" for row in rows),
        "gap": sum(row.get("status") == "GAP" for row in rows),
        "duplicate": sum(row.get("status") == "DUPLICATE" for row in rows),
        "rewind": sum(row.get("status") == "RESET_OR_REWIND" for row in rows),
    }


def prometheus_metric_count(context: dict, metric_type: str) -> int:
    values = context.get("prometheus", {}).get("uplinks_5m", {}).get("data", {}).get("result", [])
    return round(sum(float(item.get("value", [0, 0])[1]) for item in values if item.get("metric", {}).get("m_type") == metric_type))


def report(context: dict, now: datetime) -> str:
    inventory = context.get("inventory", {})
    gateways = inventory.get("gateways", [])
    devices = inventory.get("devices", [])
    health = context.get("health_checks", [])
    latest_health = health[-1].get("status", "UNKNOWN") if health else "NO_DATA"
    check_status = health[-1].get("check_status", {}) if health else {}
    docker = health[-1].get("docker_summary", {}) if health else {}
    resources = health[-1].get("host_resources", {}) if health else {}
    uplinks = uplink_summary(now)
    gateway_counts = {status: sum(item.get("status") == status for item in gateways) for status in ("ACTIVE", "INACTIVE", "NEVER_SEEN")}
    device_counts = {status: sum(item.get("status") == status for item in devices) for status in ("ACTIVE", "INACTIVE", "NEVER_SEEN")}
    failed = sum(value != "ok" for value in check_status.values())
    healthy = sum(value == "ok" for value in check_status.values())
    prometheus_ok = context.get("prometheus", {}).get("chirpstack_target", {}).get("data", {}).get("result", [])
    alerts = []
    if failed:
        alerts.append(f"⚠️ Servicios con advertencias o error: {failed}")
    if docker.get("restarts", 0):
        alerts.append(f"⚠️ Reinicios de contenedores: {docker['restarts']}")
    if docker.get("oom_kill", 0):
        alerts.append(f"🚨 OOM Kill: {docker['oom_kill']}")
    if uplinks["gap"]:
        alerts.append(f"⚠️ Saltos de FCntUp: {uplinks['gap']}")
    if gateway_counts["INACTIVE"]:
        alerts.append(f"⚠️ Gateways inactivos: {gateway_counts['INACTIVE']}")
    if not alerts:
        alerts.append("✅ Sin alertas críticas")
    return "\n".join([
        "📊 INFORME CHIRPSTACK",
        f"{now:%Y-%m-%d %H:%M} Bogotá | Datos del día actual",
        "",
        "🧩 SERVICIOS",
        f"Operativos: {healthy}", f"Advertencias o caídos: {failed}",
        f"Reinicios: {docker.get('restarts', 0)}", f"OOM Kill: {docker.get('oom_kill', 0)}",
        "",
        "📈 PROMETHEUS",
        f"Target ChirpStack: {'UP' if prometheus_ok else 'DOWN'}",
        f"Uplinks últimos 5 min: {prometheus_metric_count(context, 'UnconfirmedDataUp') + prometheus_metric_count(context, 'ConfirmedDataUp')}",
        f"Join requests últimos 5 min: {prometheus_metric_count(context, 'JoinRequest')}",
        "",
        "📡 TRÁFICO Y FCNTUP",
        f"Uplinks registrados: {uplinks['total']}", f"Devices con uplinks: {uplinks['devices']}",
        f"Secuencias correctas: {uplinks['ok']}", f"Saltos: {uplinks['gap']}",
        f"Duplicados: {uplinks['duplicate']}", f"Retrocesos/reset: {uplinks['rewind']}",
        "",
        "📶 GATEWAYS",
        f"Registrados: {len(gateways)}", f"Activos: {gateway_counts['ACTIVE']}",
        f"Inactivos: {gateway_counts['INACTIVE']}", f"Nunca vistos: {gateway_counts['NEVER_SEEN']}",
        "",
        "📟 DEVICES",
        f"Registrados: {len(devices)}", f"Activos: {device_counts['ACTIVE']}",
        f"Inactivos: {device_counts['INACTIVE']}", f"Nunca vistos: {device_counts['NEVER_SEEN']}",
        f"Aplicaciones: {len({item.get('application_name') for item in devices if item.get('application_name')})}",
        "",
        "🖥 RECURSOS",
        f"Disco usado: {resources.get('disk_usage_percent', 'N/D')}%",
        f"Memoria disponible: {resources.get('memory_available_percent', 'N/D')}%",
        f"Carga promedio: {resources.get('load_average', 'N/D')}",
        "",
        "🚨 ALERTAS",
        *alerts,
    ])


def main() -> None:
    if not TOKEN or not CHAT_IDS:
        raise RuntimeError("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_IDS_ADMIN")
    sent_slot = ""
    print(f"Informe Telegram programado: {sorted(REPORT_TIMES)} {TIMEZONE.key}", flush=True)
    while True:
        now = datetime.now(TIMEZONE)
        slot = f"{now:%Y-%m-%d %H:%M}"
        if now.strftime("%H:%M") in REPORT_TIMES and slot != sent_slot:
            try:
                message = report(get_context(), now)
                save_report(message, now)
                for chat_id in CHAT_IDS:
                    send_message(chat_id, message)
                sent_slot = slot
                print(f"Informe enviado: {slot}", flush=True)
            except Exception as exc:
                print(f"No se pudo enviar el informe: {exc}", flush=True)
        time.sleep(20)


if __name__ == "__main__":
    main()
