#!/usr/bin/env python3
"""Local, read-only LLM facade for the ChirpStack monitor."""

import json
import os
import re
from datetime import datetime, timezone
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
CHIRPSTACK_API_URL = os.getenv("CHIRPSTACK_API_URL", "http://127.0.0.1:8090").rstrip("/")
CHIRPSTACK_API_TOKEN = os.getenv("CHIRPSTACK_API_TOKEN", "")
CHIRPSTACK_TENANT_ID = os.getenv("CHIRPSTACK_TENANT_ID", "")
DEVICE_ACTIVE_HOURS = int(os.getenv("DEVICE_ACTIVE_THRESHOLD_HOURS", "24"))
GATEWAY_ACTIVE_MINUTES = int(os.getenv("GATEWAY_ACTIVE_THRESHOLD_MINUTES", "5"))
HEALTH_LOG = ROOT / os.getenv("AGENT_OUTPUT", "logs/agent/health.jsonl")
UPLINK_DIR = ROOT / "logs/uplinks"

ALLOWED_TOOLS = {
    "get_health_status": "Últimos resultados del agente de monitoreo.",
    "get_uplink_audit": "Últimos uplinks y estados FCntUp del auditor.",
    "get_prometheus_metrics": "Consultas PromQL predefinidas de solo lectura.",
    "get_gateway_status": "Estado y última actividad de gateways registrados.",
    "get_device_status": "Estado, aplicación y última actividad de devices registrados.",
}
SCOPE_TERMS = (
    "chirpstack", "uplink", "fcnt", "gateway", "lorawan", "mqtt", "prometheus",
    "grafana", "redis", "postgres", "docker", "contenedor", "servicio", "health",
    "salud", "métrica", "metricas", "métricas", "log", "logs", "dispositivo",
    "dev eui", "dev_eui", "servidor", "reinicio", "reinicios", "region", "región",
    "activo", "activos", "inactivo", "inactivos", "device", "devices", "último gateway", "inventario",
)
CONVERSATIONAL_TERMS = (
    "contexto", "qué puedes", "que puedes", "quién eres", "quien eres", "ayuda",
    "capacidades", "qué información tienes", "que informacion tienes", "cómo funciona",
    "como funciona", "qué sabes", "que sabes", "hola", "buenas",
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


def api_get(path: str, params: dict[str, str]) -> dict[str, Any]:
    if not CHIRPSTACK_API_TOKEN:
        return {"status": "error", "error": "CHIRPSTACK_API_TOKEN no configurado"}
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(
        f"{CHIRPSTACK_API_URL}{path}?{query}", method="GET",
        headers={"Authorization": f"Bearer {CHIRPSTACK_API_TOKEN}", "User-Agent": "ChirpStackLLMMonitor/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return {"status": "ok", "data": json.load(response)}
    except (urllib.error.HTTPError, urllib.error.URLError, json.JSONDecodeError) as exc:
        return {"status": "error", "error": str(exc)}


def parse_time(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def activity_status(last_seen: Any, threshold_seconds: int) -> str:
    timestamp = parse_time(last_seen)
    if timestamp is None:
        return "NEVER_SEEN"
    age = (datetime.now(timezone.utc) - timestamp).total_seconds()
    return "ACTIVE" if age <= threshold_seconds else "INACTIVE"


def inventory_snapshot(uplinks: list[dict[str, Any]]) -> dict[str, Any]:
    gateways_response = api_get("/api/gateways", {"limit": "100"})
    if gateways_response.get("status") != "ok":
        return {"status": "error", "error": gateways_response.get("error")}
    gateways = gateways_response["data"].get("result", [])
    gateway_by_id = {item.get("gatewayId"): item for item in gateways}
    gateway_summary = []
    for item in gateways:
        state = item.get("state")
        status = activity_status(item.get("lastSeenAt"), GATEWAY_ACTIVE_MINUTES * 60)
        if state == "ONLINE":
            status = "ACTIVE"
        gateway_summary.append({
            "name": item.get("name"), "gateway_id": item.get("gatewayId"),
            "status": status, "state": state, "last_seen_at": item.get("lastSeenAt"),
            "region": item.get("properties", {}).get("region_common_name"),
        })

    tenant_id = CHIRPSTACK_TENANT_ID or (gateways[0].get("tenantId") if gateways else "")
    applications_response = api_get("/api/applications", {"tenantId": tenant_id, "limit": "100"}) if tenant_id else {"status": "error", "error": "tenantId no configurado"}
    devices: list[dict[str, Any]] = []
    if applications_response.get("status") == "ok":
        for application in applications_response["data"].get("result", []):
            response = api_get("/api/devices", {"applicationId": application["id"], "limit": "100"})
            if response.get("status") != "ok":
                continue
            for device in response["data"].get("result", []):
                recent = next((row for row in reversed(uplinks) if row.get("dev_eui") == device.get("devEui")), {})
                gateway_id = (recent.get("gateway_ids") or [None])[0]
                devices.append({
                    "application_name": application.get("name"), "application_id": application.get("id"),
                    "device_name": device.get("name"), "dev_eui": device.get("devEui"),
                    "status": activity_status(device.get("lastSeenAt"), DEVICE_ACTIVE_HOURS * 3600),
                    "last_seen_at": device.get("lastSeenAt"),
                    "last_gateway_id": gateway_id,
                    "last_gateway_name": gateway_by_id.get(gateway_id, {}).get("name") if gateway_id else None,
                })
    return {
        "status": "ok", "gateways": gateway_summary, "devices": devices,
        "thresholds": {"device_active_hours": DEVICE_ACTIVE_HOURS, "gateway_active_minutes": GATEWAY_ACTIVE_MINUTES},
    }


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


def local_context(detail: bool = False) -> dict[str, Any]:
    uplink_files = sorted(UPLINK_DIR.glob("uplinks-*.jsonl"))
    uplinks = read_tail(uplink_files[-1]) if uplink_files else []
    return {
        "health_checks": compact_health(read_tail(HEALTH_LOG)),
        "uplinks": uplinks,
        "prometheus": prometheus_snapshot(),
        "inventory": inventory_snapshot(uplinks),
        "sources": {
            "health_log": str(HEALTH_LOG),
            "uplink_log": str(uplink_files[-1]) if uplink_files else None,
            "prometheus_url": PROMETHEUS_URL,
            "chirpstack_api_url": CHIRPSTACK_API_URL,
        },
    }


def question_context(question: str) -> dict[str, Any]:
    context = local_context()
    inventory = context.get("inventory", {})
    if inventory.get("status") != "ok":
        return context
    normalized = question.casefold()
    wants_gateway = "gateway" in normalized or "gateways" in normalized
    wants_device = "device" in normalized or "dispositivo" in normalized
    wants_counts = any(term in normalized for term in ("cuánt", "cuant", "cantidad", "resumen", "total"))
    wants_detail = any(term in normalized for term in ("qué ", "cuales", "cuáles", "muestra", "nombre", "gateway id", "deveui", "identificador", "detalle"))
    gateways = inventory.get("gateways", [])
    devices = inventory.get("devices", [])
    asks_inactive = "inactiv" in normalized
    asks_active = bool(re.search(r"\bactiv(?:o|a|os|as|idad)\b", normalized))
    is_meta = any(term in normalized for term in CONVERSATIONAL_TERMS)
    application_matches = {
        item.get("application_name") for item in devices
        if item.get("application_name") and str(item["application_name"]).casefold() in normalized
    }
    if is_meta:
        context["health_checks"] = context["health_checks"][-1:]
        context["uplinks"] = []
        context["prometheus"] = {name: {"status": value.get("status")} for name, value in context.get("prometheus", {}).items()}
    if wants_counts:
        context["health_checks"] = context["health_checks"][-1:]
        context["uplinks"] = []
        context["prometheus"] = {name: {"status": value.get("status")} for name, value in context.get("prometheus", {}).items()}
    if wants_counts and not wants_detail:
        context["inventory"] = {
            "status": "ok",
            "gateway_counts": {status: sum(item.get("status") == status for item in gateways) for status in ("ACTIVE", "INACTIVE", "NEVER_SEEN")},
            "device_counts": {status: sum(item.get("status") == status for item in devices) for status in ("ACTIVE", "INACTIVE", "NEVER_SEEN")},
            "thresholds": inventory.get("thresholds", {}),
        }
    elif wants_gateway and not wants_device:
        selected = gateways
        if asks_inactive and not asks_active:
            selected = [item for item in gateways if item.get("status") == "INACTIVE"]
        elif asks_active and not asks_inactive:
            selected = [item for item in gateways if item.get("status") == "ACTIVE"]
        context["inventory"] = {"status": "ok", "gateways": selected, "thresholds": inventory.get("thresholds", {})}
        context["health_checks"] = context["health_checks"][-1:]
        context["uplinks"] = context["uplinks"][-5:]
    elif wants_device:
        selected = devices
        if application_matches:
            selected = [item for item in selected if item.get("application_name") in application_matches]
        if asks_inactive and not asks_active:
            selected = [item for item in devices if item.get("status") == "INACTIVE"]
        elif asks_active and not asks_inactive:
            selected = [item for item in devices if item.get("status") == "ACTIVE"]
        context["inventory"] = {"status": "ok", "devices": selected, "thresholds": inventory.get("thresholds", {})}
        context["health_checks"] = context["health_checks"][-1:]
        context["uplinks"] = context["uplinks"][-5:]
    else:
        context["inventory"] = {
            "status": "ok",
            "gateway_counts": {status: sum(item.get("status") == status for item in gateways) for status in ("ACTIVE", "INACTIVE", "NEVER_SEEN")},
            "device_counts": {status: sum(item.get("status") == status for item in devices) for status in ("ACTIVE", "INACTIVE", "NEVER_SEEN")},
            "thresholds": inventory.get("thresholds", {}),
        }
    return context


def ask_llm(question: str, context: dict[str, Any]) -> str:
    if not CLIENT_ID or not CLIENT_SECRET:
        raise RuntimeError("Faltan CF_ACCESS_CLIENT_ID o CF_ACCESS_CLIENT_SECRET")
    system = (
        "Eres el monitor del servidor ChirpStack local. Solo puedes responder "
        "sobre el estado, métricas, uplinks, servicios y configuración de este "
        "servidor. Responde de forma natural y clara, como un operador técnico, "
        "incluyendo una breve explicación cuando sea útil. Si preguntan por tus "
        "capacidades o contexto, explica qué datos locales puedes consultar. Si "
        "preguntan por otro tema, indica amablemente que estás limitado a "
        "ChirpStack. Usa únicamente el contexto entregado y no inventes datos. "
        "Cuando informes un hallazgo de un dispositivo, muestra siempre "
        "aplicación, nombre del dispositivo, estado FCntUp, contador anterior, "
        "contador actual y diferencia. Usa el devEUI solo como referencia "
        "secundaria y avisa si faltan nombres. Para consultas de inventario "
        "muestra nombres e IDs; para informes generales usa únicamente cantidades."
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
    return any(term in normalized for term in SCOPE_TERMS + CONVERSATIONAL_TERMS)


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
            answer = ask_llm(question, question_context(question))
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
