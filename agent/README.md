# Agente local de monitoreo

Este agente ejecuta pruebas activas y de solo lectura sobre el despliegue local
de ChirpStack. Todavía no reinicia servicios ni envía datos a un servidor
central.

## Prueba única

Desde la raíz del repositorio:

```bash
python3 agent/monitor_agent.py --once
```

El resultado se imprime en pantalla y se guarda en:

```text
logs/agent/health.jsonl
```

## Ejecución continua

```bash
AGENT_SERVER_ID=chirpstack-01 AGENT_INTERVAL_SECONDS=60 \
  python3 agent/monitor_agent.py
```

Variables disponibles:

- `AGENT_SERVER_ID`: identificador lógico del servidor.
- `AGENT_INTERVAL_SECONDS`: intervalo entre comprobaciones.
- `AGENT_OUTPUT`: ruta del archivo JSONL.
- `COMPOSE_FILE`: ruta alternativa al Compose.

## Pruebas realizadas

- ChirpStack `/health` y UI.
- REST API.
- Prometheus `/-/ready`.
- Grafana `/api/health`.
- PostgreSQL con `pg_isready`.
- Redis con `PING`.
- MQTT mediante publicación de prueba.
- Estado, healthcheck, reinicios y OOM de contenedores.
- Target `up{job="chirpstack"}` de Prometheus.
- Incremento de uplinks durante los últimos cinco minutos.
- Estadísticas recientes de gateways.
- Puerto TCP de Basics Station (`3001`).
- Uso de disco, memoria disponible y carga del host.

El agente no ejecuta downlinks, no modifica configuraciones y no reinicia
contenedores. El envío al servidor central se añadirá después de validar esta
fase local.

## Servicio local LLM

`llm_monitor.py` expone una API local de solo lectura para consultar el estado
de este servidor mediante el LLM configurado en `.env`. En esta primera fase
no ejecuta comandos, no modifica servicios y no atiende Telegram.

La unidad preparada es `chirpstack-llm-monitor.service` y escucha únicamente
en `127.0.0.1:8787`:

```bash
sudo cp agent/chirpstack-llm-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now chirpstack-llm-monitor.service
curl http://127.0.0.1:8787/health
```

Endpoints iniciales:

- `GET /health`: disponibilidad del servicio.
- `GET /tools`: herramientas permitidas en modo solo lectura.
- `GET /context`: últimos resultados del agente y del auditor de uplinks.
- `POST /ask`: pregunta JSON con `{"question":"..."}`.

El contexto combina el último `health.jsonl` del agente, el JSONL diario del
auditor de `FCntUp` y consultas directas de solo lectura a Prometheus para el
target de ChirpStack, uplinks de los últimos cinco minutos y estadísticas de
gateways. Las consultas PromQL están fijadas en el código; no se acepta PromQL
arbitrario desde el usuario.

También consulta en modo GET la API REST local para inventariar gateways,
aplicaciones y devices. Un gateway se considera activo si tiene actividad en
los últimos cinco minutos; un device, si su `lastSeenAt` está dentro de las
últimas 24 horas. Ambos umbrales son configurables en `.env`. Las consultas
detalladas muestran nombres e IDs; los informes generales deben mostrar solo
totales.

Las credenciales del proveedor LLM solo se leen desde `.env`; nunca deben
versionarse. Las herramientas activas y las pruebas con Telegram se añadirán
en fases posteriores.

## Bot de Telegram

El transporte está en `telegram_bot.py` y su unidad en
`chirpstack-telegram-bot.service`. Responde `/start` y `/help`, y envía las
preguntas autorizadas al monitor LLM local mediante `LLM_MONITOR_URL`. El bot
usa polling de Telegram, no abre puertos entrantes y lee el token desde `.env`.
El comando `/report` devuelve el último informe completo guardado por el
servicio de reportes.
La memoria conversacional se conserva por `chat_id` durante 30 minutos de
inactividad; `/start` y `/reset` la eliminan.

Instalación y activación, después de activar primero el monitor LLM:

```bash
sudo cp agent/chirpstack-telegram-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now chirpstack-telegram-bot.service
```

## Informes programados

`telegram_report.py` envía un resumen numérico a los administradores a las
08:00, 13:00 y 20:00 de Bogotá (`America/Bogota`). El informe solo contiene
cantidades de gateways y devices; los nombres e IDs se consultan bajo demanda
por el bot. Cada informe se conserva en `logs/reports/` para `/report`.

```bash
sudo cp agent/chirpstack-telegram-report.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now chirpstack-telegram-report.service
```

## Instalación como servicio systemd

La unidad está preparada en
[`chirpstack-monitor-agent.service`](chirpstack-monitor-agent.service).
Después de revisar sus rutas y el identificador del servidor:

```bash
sudo cp agent/chirpstack-monitor-agent.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now chirpstack-monitor-agent.service
```

Verificación:

```bash
systemctl status chirpstack-monitor-agent.service
journalctl -u chirpstack-monitor-agent.service -f
tail -f logs/agent/health.jsonl
```

El usuario del servicio debe tener acceso al socket Docker, normalmente
mediante el grupo `docker`. La unidad no concede permisos de reinicio ni
modifica la configuración de los servicios.

## Auditor permanente de `FCntUp`

El auditor persistente está en `uplink_auditor.py` y su unidad en
`chirpstack-uplink-auditor.service`. Escucha los uplinks de aplicación,
mantiene el último contador por `devEui` en `logs/uplinks/state.json` y crea un
archivo JSONL diario en `logs/uplinks/`.

Prueba puntual con el siguiente uplink:

```bash
UPLINK_AUDIT_DIR=/tmp/uplink-audit \
UPLINK_STATE_FILE=/tmp/uplink-audit/state.json \
python3 agent/uplink_auditor.py --once
```

Instalación permanente, después de revisar la unidad:

```bash
sudo cp agent/chirpstack-uplink-auditor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now chirpstack-uplink-auditor.service
```

Estados registrados:

- `FIRST`: primer contador conocido o estado aún no existente.
- `OK`: incrementó exactamente en uno.
- `GAP`: saltó uno o más contadores.
- `DUPLICATE`: repitió el mismo contador.
- `RESET_OR_REWIND`: el contador disminuyó.

Cada registro conserva también `application_name` y `device_name` tomados de
`deviceInfo` del uplink. Las respuestas operativas deben identificar primero
la aplicación y el dispositivo por nombre; el `devEUI` se reserva como dato de
referencia cuando sea necesario. Los registros históricos que solo contienen
`dev_eui` no pueden recuperar nombres retroactivamente.

El estado se guarda después de cada mensaje, por lo que un reinicio del
auditor no pierde el último `fCnt` conocido. El proceso no publica downlinks ni
modifica la configuración de ChirpStack.
