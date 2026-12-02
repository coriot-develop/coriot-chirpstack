#!/usr/bin/env python3
"""Minimal Telegram bot transport; LLM integration is added in a later phase."""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
API = f"https://api.telegram.org/bot{TOKEN}"
POLL_TIMEOUT = int(os.getenv("TELEGRAM_POLL_TIMEOUT_SECONDS", "25"))
LLM_URL = os.getenv("LLM_MONITOR_URL", "http://127.0.0.1:8787").rstrip("/")
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
ADMIN_IDS = {
    item.strip() for item in os.getenv("TELEGRAM_CHAT_IDS_ADMIN", "").split(",") if item.strip()
}
START_MESSAGE = "Hola Juan 👋\n¿Qué información necesitas sobre tu servidor ChirpStack? Usa /help para ver ejemplos."

HELP_MESSAGE = """Bot de monitoreo ChirpStack activo.

Puedo consultar, en modo solo lectura:
• Estado de ChirpStack y sus servicios.
• Prometheus, métricas y targets.
• Uplinks recientes y auditoría de FCntUp.
• Saltos, duplicados o retrocesos de contadores.
• Estado de gateways, MQTT, Redis, PostgreSQL y Docker.
• Salud y recursos del servidor.

Ejemplos de preguntas:
• ¿Cuál es el estado actual de ChirpStack y Prometheus?
• ¿Hay uplinks recientes?
• ¿Se detectaron saltos de FCntUp?
• ¿Qué dispositivos tienen problemas de contador?
• ¿Qué gateways están inactivos? Muéstrame nombre e ID.
• ¿Qué devices activos hay en una aplicación?
• ¿Qué gateway recibió el último uplink de un device?
• ¿Hay servicios caídos o contenedores reiniciándose?
• ¿Cómo está MQTT y cuándo fue el último evento?

No puedo modificar servicios, reiniciar contenedores ni enviar downlinks.

Usa /help para mostrar este mensaje nuevamente."""


def telegram(method: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    if not TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN no está configurado")
    encoded = urllib.parse.urlencode(data or {}).encode()
    request = urllib.request.Request(
        f"{API}/{method}", data=encoded, method="POST",
        headers={"User-Agent": "ChirpStackTelegramBot/1.0"},
    )
    with urllib.request.urlopen(request, timeout=POLL_TIMEOUT + 10) as response:
        result = json.load(response)
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API error en {method}")
    return result


def send_message(chat_id: str, text: str) -> None:
    # Telegram limits messages to 4096 characters.
    for start in range(0, len(text), 4000):
        telegram("sendMessage", {"chat_id": chat_id, "text": text[start:start + 4000]})


def ask_monitor(question: str) -> str:
    payload = json.dumps({"question": question}).encode()
    request = urllib.request.Request(
        f"{LLM_URL}/ask", data=payload, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "ChirpStackTelegramBot/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=LLM_TIMEOUT) as response:
            result = json.load(response)
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError("El monitor LLM no está disponible") from exc
    if "answer" not in result:
        raise RuntimeError(result.get("error", "Respuesta inválida del monitor LLM"))
    return str(result["answer"])


def handle_update(update: dict[str, Any]) -> None:
    message = update.get("message", {})
    chat = message.get("chat", {})
    chat_id = str(chat.get("id", ""))
    text = str(message.get("text", "")).strip()
    if not chat_id or not text:
        return
    if chat_id not in ADMIN_IDS:
        return
    if text == "/start":
        send_message(chat_id, START_MESSAGE)
        return
    if text == "/help":
        send_message(chat_id, HELP_MESSAGE)
        return
    try:
        send_message(chat_id, ask_monitor(text))
    except RuntimeError as exc:
        send_message(chat_id, f"No pude consultar el monitor: {exc}")


def main() -> None:
    offset = 0
    print("Bot Telegram ChirpStack iniciado", flush=True)
    while True:
        try:
            result = telegram("getUpdates", {
                "offset": offset,
                "timeout": POLL_TIMEOUT,
                "allowed_updates": json.dumps(["message"]),
            })
            for update in result.get("result", []):
                offset = max(offset, int(update.get("update_id", 0)) + 1)
                handle_update(update)
        except Exception as exc:  # keep the transport alive after transient errors
            print(f"Telegram temporalmente no disponible: {exc}", flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()
