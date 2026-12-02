#!/usr/bin/env python3
"""Local, read-only LLM facade for the ChirpStack monitor."""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = os.getenv("LLM_BASE_URL", "https://fotonia.quantaiot.co/v1").rstrip("/")
MODEL = os.getenv("LLM_MODEL", "qwen2.5-7b-instruct-1m")
CLIENT_ID = os.getenv("CF_ACCESS_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("CF_ACCESS_CLIENT_SECRET", "")
BIND = os.getenv("LLM_MONITOR_BIND", "127.0.0.1")
PORT = int(os.getenv("LLM_MONITOR_PORT", "8787"))
TIMEOUT = int(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://127.0.0.1:9090").rstrip("/")
HEALTH_LOG = ROOT / os.getenv("AGENT_OUTPUT", "logs/agent/health.jsonl")
UPLINK_DIR = ROOT / "logs/uplinks"

ALLOWED_TOOLS = {
    "get_health_status": "Últimos resultados del agente de monitoreo.",
    "get_uplink_audit": "Últimos uplinks y estados FCntUp del auditor.",
    "get_prometheus_metrics": "Consultas PromQL predefinidas de solo lectura.",
}
SCOPE_TERMS = (
    "chirpstack", "uplink", "fcnt", "gateway", "lorawan", "mqtt", "prometheus",
    "grafana", "redis", "postgres", "docker", "contenedor", "servicio", "health",
    "salud", "métrica", "metricas", "métricas", "log", "logs", "dispositivo",
    "dev eui", "dev_eui", "servidor", "reinicio", "reinicios", "region", "región",
)
OUT_OF_SCOPE = "Estoy configurado exclusivamente para supervisar este servidor ChirpStack."


def read_tail(path: Path, limit: int = 20) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream.readlines()[-limit:]:
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                rows.append(value)
    return rows


def compact_health(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    compact: list[dict[str, Any]] = []
    for row in rows[-5:]:
        checks = row.get("checks", {})
        compact.append({
            "observed_at": row.get("observed_at"),
            "status": row.get("status"),
            "failed_checks": row.get("failed_checks", []),
            "warning_checks": row.get("warning_checks", []),
            "check_status": {name: value.get("status") for name, value in checks.items() if isinstance(value, dict)},
            "prometheus": {
                "target": checks.get("prometheus_query", {}).get("values", []),
                "uplinks_5m": checks.get("recent_uplinks", {}).get("values", []),
                "gateway_stats_5m": checks.get("recent_gateway_stats", {}).get("values", []),
            },
        })
    return compact


def prometheus_query(query: str) -> dict[str, Any]:
    url = f"{PROMETHEUS_URL}/api/v1/query?query={urllib.parse.quote(query)}"
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            result = json.load(response)
        return {"status": "ok", "query": query, "data": result.get("data", {})}
    except (urllib.error.URLError, json.JSONDecodeError) as exc:
        return {"status": "error", "query": query, "error": str(exc)}


def prometheus_snapshot() -> dict[str, Any]:
    queries = {
        "chirpstack_target": 'up{job="chirpstack"}',
        "uplinks_5m": "increase(uplink_count_total[5m])",
        "gateway_stats_5m": 'increase(gateway_backend_mqtt_events_total{event="stats"}[5m])',
    }
    return {name: prometheus_query(query) for name, query in queries.items()}


def local_context() -> dict[str, Any]:
    uplink_files = sorted(UPLINK_DIR.glob("uplinks-*.jsonl"))
    return {
        "health_checks": compact_health(read_tail(HEALTH_LOG)),
        "uplinks": read_tail(uplink_files[-1]) if uplink_files else [],
        "prometheus": prometheus_snapshot(),
        "sources": {
            "health_log": str(HEALTH_LOG),
            "uplink_log": str(uplink_files[-1]) if uplink_files else None,
            "prometheus_url": PROMETHEUS_URL,
        },
    }


def ask_llm(question: str, context: dict[str, Any]) -> str:
    if not CLIENT_ID or not CLIENT_SECRET:
        raise RuntimeError("Faltan CF_ACCESS_CLIENT_ID o CF_ACCESS_CLIENT_SECRET")
    system = (
        "Eres el monitor del servidor ChirpStack local. Solo puedes responder "
        "sobre el estado, métricas, uplinks, servicios y configuración de este "
        "servidor. Si preguntan por otro tema, responde que estás limitado a "
        "ChirpStack. Usa únicamente el contexto entregado y no inventes datos."
    )
    payload = json.dumps({
        "model": MODEL,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Contexto local:\n{json.dumps(context, ensure_ascii=False)}\n\nPregunta: {question}"},
        ],
    }).encode()
    request = urllib.request.Request(
        f"{BASE_URL}/chat/completions", data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (compatible; ChirpStackLLMMonitor/1.0)", "CF-Access-Client-Id": CLIENT_ID,
                 "CF-Access-Client-Secret": CLIENT_SECRET}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"LLM HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"LLM no disponible: {exc.reason}") from exc
    try:
        return result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Respuesta LLM con formato inesperado") from exc


def is_in_scope(question: str) -> bool:
    normalized = question.casefold()
    return any(term in normalized for term in SCOPE_TERMS)


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"status": "ok", "service": "chirpstack-llm-monitor"})
        elif self.path == "/tools":
            self._send(200, {"mode": "read-only", "tools": ALLOWED_TOOLS})
        elif self.path == "/context":
            self._send(200, local_context())
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/ask":
            self._send(404, {"error": "not_found"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(size))
            question = str(body.get("question", "")).strip()
            if not question:
                raise ValueError("question es obligatoria")
            if not is_in_scope(question):
                self._send(200, {"answer": OUT_OF_SCOPE, "model": MODEL, "source": "scope_guard"})
                return
            answer = ask_llm(question, local_context())
            self._send(200, {"answer": answer, "model": MODEL})
        except (ValueError, json.JSONDecodeError) as exc:
            self._send(400, {"error": str(exc)})
        except RuntimeError as exc:
            self._send(502, {"error": str(exc)})

    def log_message(self, format: str, *args: Any) -> None:
        return


def main() -> None:
    server = ThreadingHTTPServer((BIND, PORT), Handler)
    print(f"LLM monitor escuchando en http://{BIND}:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
