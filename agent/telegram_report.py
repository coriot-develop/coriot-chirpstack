#!/usr/bin/env python3
"""Scheduled read-only Telegram summary for the local ChirpStack monitor."""

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
API = f"https://api.telegram.org/bot{TOKEN}"
CHAT_IDS = [item.strip() for item in os.getenv("TELEGRAM_CHAT_IDS_ADMIN", "").split(",") if item.strip()]
MONITOR_URL = os.getenv("LLM_MONITOR_URL", "http://127.0.0.1:8787").rstrip("/")
TIMEZONE = ZoneInfo(os.getenv("TELEGRAM_REPORT_TIMEZONE", "America/Bogota"))
REPORT_TIMES = {item.strip() for item in os.getenv("TELEGRAM_REPORT_TIMES", "08:00,13:00,20:00").split(",") if item.strip()}


def get_context() -> dict:
    request = urllib.request.Request(f"{MONITOR_URL}/context", method="GET")
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def send_message(chat_id: str, text: str) -> None:
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    request = urllib.request.Request(f"{API}/sendMessage", data=data, method="POST")
    with urllib.request.urlopen(request, timeout=30):
        pass


def report(context: dict, now: datetime) -> str:
    inventory = context.get("inventory", {})
    gateways = inventory.get("gateways", [])
    devices = inventory.get("devices", [])
    health = context.get("health_checks", [])
    latest_health = health[-1].get("status", "UNKNOWN") if health else "NO_DATA"
    gateway_counts = {status: sum(item.get("status") == status for item in gateways) for status in ("ACTIVE", "INACTIVE", "NEVER_SEEN")}
    device_counts = {status: sum(item.get("status") == status for item in devices) for status in ("ACTIVE", "INACTIVE", "NEVER_SEEN")}
    return "\n".join([
        "📊 INFORME ChirpStack",
        f"📅 {now:%Y-%m-%d %H:%M} ({now.tzname()})",
        f"🖥 Estado general: {latest_health}",
        "",
        "📡 GATEWAYS",
        f"Activos: {gateway_counts['ACTIVE']}",
        f"Inactivos: {gateway_counts['INACTIVE']}",
        f"Nunca vistos: {gateway_counts['NEVER_SEEN']}",
        f"Total: {len(gateways)}",
        "",
        "📟 DEVICES",
        f"Activos: {device_counts['ACTIVE']}",
        f"Inactivos: {device_counts['INACTIVE']}",
        f"Nunca vistos: {device_counts['NEVER_SEEN']}",
        f"Total: {len(devices)}",
        "",
        "ℹ️ Informe resumido. Usa Telegram para consultar nombres e IDs detallados.",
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
                for chat_id in CHAT_IDS:
                    send_message(chat_id, message)
                sent_slot = slot
                print(f"Informe enviado: {slot}", flush=True)
            except Exception as exc:
                print(f"No se pudo enviar el informe: {exc}", flush=True)
        time.sleep(20)


if __name__ == "__main__":
    main()
