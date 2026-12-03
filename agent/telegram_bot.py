#!/usr/bin/env python3
"""Minimal Telegram bot transport; LLM integration is added in a later phase."""

import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
try:
    from telegram_report import get_context, report
except ModuleNotFoundError:
    from agent.telegram_report import get_context, report
from typing import Any

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
API = f"https://api.telegram.org/bot{TOKEN}"
POLL_TIMEOUT = int(os.getenv("TELEGRAM_POLL_TIMEOUT_SECONDS", "25"))
LLM_URL = os.getenv("LLM_MONITOR_URL", "http://127.0.0.1:8787").rstrip("/")
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
REPORT_DIR = Path(__file__).resolve().parents[1] / "logs/reports"
MEMORY_DB = Path(__file__).resolve().parents[1] / "logs/telegram_sessions.sqlite3"
MEMORY_TTL_SECONDS = int(os.getenv("TELEGRAM_MEMORY_TTL_MINUTES", "30")) * 60
MEMORY_MAX_TURNS = int(os.getenv("TELEGRAM_MEMORY_MAX_TURNS", "6"))
ADMIN_IDS = {
    item.strip() for item in os.getenv("TELEGRAM_CHAT_IDS_ADMIN", "").split(",") if item.strip()
}
START_MESSAGE = "Hola Juan 👋\n¿Qué información necesitas sobre tu servidor ChirpStack? Usa /help para ver ejemplos."

HELP_MESSAGE = """Comandos disponibles:

/start — inicia o reinicia la conversación.
/reset — borra la memoria de la conversación actual.
/report — genera un informe completo actualizado.
/help — muestra esta ayuda.

Después de usar /start, puedes hacer preguntas sobre el servidor ChirpStack."""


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
    text = clean_answer(text)
    for start in range(0, len(text), 4000):
        telegram("sendMessage", {"chat_id": chat_id, "text": text[start:start + 4000]})


def clean_answer(text: str) -> str:
    """Render common LLM Markdown safely as plain Telegram text."""
    lines = []
    for line in text.splitlines():
        stripped = line.lstrip()
        indent = line[:len(line) - len(stripped)]
        if stripped.startswith("* ") or stripped.startswith("- "):
            line = f"{indent}• {stripped[2:]}"
        lines.append(line)
    return "\n".join(lines).replace("**", "").replace("__", "").replace("`", "").strip()


def memory_connection() -> sqlite3.Connection:
    MEMORY_DB.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(MEMORY_DB)
    connection.execute("CREATE TABLE IF NOT EXISTS sessions (chat_id TEXT PRIMARY KEY, updated_at INTEGER NOT NULL, history TEXT NOT NULL)")
    return connection


def clear_memory(chat_id: str) -> None:
    with memory_connection() as connection:
        connection.execute("DELETE FROM sessions WHERE chat_id = ?", (chat_id,))


def load_memory(chat_id: str) -> list[dict[str, str]]:
    now = int(time.time())
    with memory_connection() as connection:
        row = connection.execute("SELECT updated_at, history FROM sessions WHERE chat_id = ?", (chat_id,)).fetchone()
        if not row:
            return []
        if now - int(row[0]) > MEMORY_TTL_SECONDS:
            connection.execute("DELETE FROM sessions WHERE chat_id = ?", (chat_id,))
            return []
        try:
            value = json.loads(row[1])
            return value if isinstance(value, list) else []
        except json.JSONDecodeError:
            return []


def save_memory(chat_id: str, history: list[dict[str, str]]) -> None:
    history = history[-MEMORY_MAX_TURNS:]
    with memory_connection() as connection:
        connection.execute(
            "INSERT INTO sessions(chat_id, updated_at, history) VALUES (?, ?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET updated_at=excluded.updated_at, history=excluded.history",
            (chat_id, int(time.time()), json.dumps(history, ensure_ascii=False)),
        )


def ask_monitor(question: str, history: list[dict[str, str]] | None = None) -> str:
    history = history or []
    if history:
        previous = "\n".join(f"{item['role']}: {item['content'][:1000]}" for item in history)
        question = f"Contexto conversacional reciente:\n{previous}\n\nPregunta actual: {question}"
    payload = json.dumps({"question": question}, ensure_ascii=False).encode()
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


def current_report() -> str:
    now = datetime.now(ZoneInfo(os.getenv("TELEGRAM_REPORT_TIMEZONE", "America/Bogota")))
    return report(get_context(), now)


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
        clear_memory(chat_id)
        send_message(chat_id, START_MESSAGE)
        return
    if text == "/reset":
        clear_memory(chat_id)
        send_message(chat_id, "Memoria de conversación reiniciada.")
        return
    if text == "/help":
        send_message(chat_id, HELP_MESSAGE)
        return
    if text == "/report":
        try:
            send_message(chat_id, current_report())
        except Exception as exc:
            send_message(chat_id, f"No pude generar el informe actualizado: {exc}")
        return
    try:
        history = load_memory(chat_id)
        answer = ask_monitor(text, history)
        save_memory(chat_id, history + [{"role": "user", "content": text}, {"role": "assistant", "content": answer}])
        send_message(chat_id, answer)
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
