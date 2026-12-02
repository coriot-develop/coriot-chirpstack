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

El estado se guarda después de cada mensaje, por lo que un reinicio del
auditor no pierde el último `fCnt` conocido. El proceso no publica downlinks ni
modifica la configuración de ChirpStack.
