#!/usr/bin/env python3
"""Minimal Telegram bot transport; LLM integration is added in a later phase."""

import json
import os
import time
import urllib.parse
import urllib.request
from typing import Any

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
API = f"https://api.telegram.org/bot{TOKEN}"
POLL_TIMEOUT = int(os.getenv("TELEGRAM_POLL_TIMEOUT_SECONDS", "25"))
ADMIN_IDS = {
    item.strip() for item in os.getenv("TELEGRAM_CHAT_IDS_ADMIN", "").split(",") if item.strip()
}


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
    telegram("sendMessage", {"chat_id": chat_id, "text": text})


def handle_update(update: dict[str, Any]) -> None:
    message = update.get("message", {})
    chat = message.get("chat", {})
    chat_id = str(chat.get("id", ""))
    text = str(message.get("text", "")).strip()
    if not chat_id or not text:
        return
    if chat_id not in ADMIN_IDS:
        return
    if text in ("/start", "/help"):
        send_message(chat_id, "Bot ChirpStack activo. La conexión con el monitor LLM se habilitará en la siguiente fase.")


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
