# Guía de configuración

Este documento explica las configuraciones principales del despliegue de
ChirpStack incluido en `chirpstack-LSCR/`.

## 1. Estructura de archivos

```text
chirpstack-LSCR/
├── docker-compose.yml
├── configuration/
│   ├── chirpstack/
│   │   ├── chirpstack.toml
│   │   └── region_*.toml
│   ├── chirpstack-gateway-bridge/
│   │   ├── chirpstack-gateway-bridge.toml
│   │   └── chirpstack-gateway-bridge-basicstation-*.toml
│   ├── mosquitto/config/mosquitto.conf
│   └── postgresql/initdb/
└── prometheus/prometheus.yml
```

## 2. Configuración de regiones LoRaWAN

Las regiones disponibles se definen en archivos `region_*.toml`. Cada archivo
contiene, entre otros valores, el identificador de región y su `topic_prefix`.

Regiones incluidas en el repositorio:

| Familia | Configuraciones |
|---|---|
| AS923 | `as923`, `as923_2`, `as923_3`, `as923_4` |
| AU915 | `au915_0` a `au915_7` |
| CN470 | `cn470_0` a `cn470_11` |
| CN779 | `cn779` |
| EU433 | `eu433` |
| EU868 | `eu868` |
| IN865 | `in865` |
| ISM2400 | `ism2400` |
| KR920 | `kr920` |
| RU864 | `ru864` |
| US915 | `us915_0` a `us915_7` |

Las regiones activas se seleccionan en `configuration/chirpstack/chirpstack.toml`:

```toml
[network]
enabled_regions=[
  "as923",
  "eu868",
  "au915_0",
  "au915_1",
  "us915_0",
  "us915_1",
]
```

Cada nombre debe coincidir exactamente con el `name` definido en un archivo de
región. Para añadir una región:

1. Confirmar que existe su archivo `region_<id>.toml`.
2. Añadir el identificador a `enabled_regions`.
3. Configurar el mismo `topic_prefix` en el Gateway Bridge.
4. Seleccionar la frecuencia y sub-banda correspondiente en el gateway.
5. Reiniciar y validar los logs de ChirpStack y del bridge.

La configuración actual usa `au915_1` como prefijo MQTT principal para el
bridge UDP. El bridge Basics Station usa `us915_1` y su archivo específico:

```text
configuration/chirpstack-gateway-bridge/
└── chirpstack-gateway-bridge-basicstation-us915_1.toml
```

No se deben mezclar regiones o sub-bandas. La región configurada en el gateway,
el bridge y ChirpStack debe representar la misma operación de radio.

## 3. Configuración MQTT

Mosquitto escucha actualmente en el puerto `1883`:

```text
listener 1883
```

Los tópicos usados por `au915_1` son:

```text
au915_1/gateway/<gateway_id>/event/<event_type>
au915_1/gateway/<gateway_id>/state/<state_type>
au915_1/gateway/<gateway_id>/command/<command_type>
```

Configuración en ChirpStack:

```toml
[gateway.mqtt]
server="tcp://mosquitto:1883"
event_topic="au915_1/gateway/+/event/+"
state_topic="au915_1/gateway/+/state/+"
command_topic="au915_1/gateway/{{ .GatewayID }}/command/down"
```

Configuración equivalente en el Gateway Bridge:

```toml
[integration.mqtt]
event_topic_template="au915_1/gateway/{{ .GatewayID }}/event/{{ .EventType }}"
state_topic_template="au915_1/gateway/{{ .GatewayID }}/state/{{ .StateType }}"
command_topic_template="au915_1/gateway/{{ .GatewayID }}/command/#"
```

El bridge usa Protobuf por defecto en su integración genérica. La integración
MQTT de ChirpStack puede usar JSON para integraciones de aplicaciones según la
configuración de `integration.mqtt`.

### Seguridad MQTT

La configuración actual permite acceso anónimo para facilitar pruebas. En
producción debe reemplazarse por autenticación y ACLs:

```text
allow_anonymous false
password_file /mosquitto/config/passwordfile
acl_file /mosquitto/config/aclfile
```

También se recomienda TLS, normalmente en un proxy o directamente en
Mosquitto, y no exponer el puerto `1883` fuera de la red privada.

## 4. Gateway Bridge

El Compose ejecuta dos variantes:

| Servicio | Protocolo | Puerto | Configuración |
|---|---|---:|---|
| `chirpstack-gateway-bridge` | Semtech UDP | `1700/udp` | Variables MQTT del Compose |
| `chirpstack-gateway-bridge-basicstation` | Basics Station | `3001/tcp` | Archivo TOML regional |

Para cambiar el bridge UDP de región, actualizar conjuntamente estas variables
en `docker-compose.yml`:

```yaml
INTEGRATION__MQTT__EVENT_TOPIC_TEMPLATE
INTEGRATION__MQTT__STATE_TOPIC_TEMPLATE
INTEGRATION__MQTT__COMMAND_TOPIC_TEMPLATE
```

Para Basics Station, cambiar el archivo de `command` y verificar el bloque
`[backend.basic_station]`, especialmente `region`, frecuencias y
concentradores.

## 5. ChirpStack Network Server

La configuración principal está en `configuration/chirpstack/chirpstack.toml`.

Valores relevantes:

| Sección | Función |
|---|---|
| `[logging]` | Nivel de logs |
| `[postgresql]` | DSN y pool de conexiones |
| `[redis]` | Servidor Redis y modo cluster |
| `[network]` | NetID y regiones activas |
| `[api]` | Bind y secreto de API |
| `[gateway.mqtt]` | Broker y tópicos de gateways |
| `[integration.mqtt]` | Integración MQTT de aplicaciones |
| `[metrics]` | Puerto de métricas |

El servicio se inicia con:

```yaml
command: -c /etc/chirpstack
```

Las variables `POSTGRESQL_HOST`, `REDIS_HOST` y `MQTT_BROKER_HOST` son
inyectadas por Docker Compose y apuntan a los nombres de servicio internos.

## 6. PostgreSQL

PostgreSQL usa el volumen `postgresqldata` y ejecuta scripts de inicialización
desde:

```text
configuration/postgresql/initdb/
```

El script inicial crea el usuario y la base de datos `chirpstack`. En
producción se debe cambiar la contraseña inicial, restringir el acceso a la
red Docker y establecer copias de seguridad periódicas.

Los scripts de inicialización solo se ejecutan automáticamente cuando el
volumen de PostgreSQL se crea por primera vez.

## 7. Redis

Redis usa el volumen `redisdata` y se ejecuta como servicio interno. El Compose
configura snapshots periódicos y desactiva AOF:

```text
--save 300 1
--save 60 100
--appendonly no
```

Si se necesita mayor durabilidad, revisar la política de persistencia y el
procedimiento de respaldo antes de cambiar estos valores.

## 8. Métricas y Grafana

ChirpStack expone métricas en el puerto `8070`. Prometheus utiliza
`prometheus/prometheus.yml` para definir el scraping y Grafana almacena sus
datos en `grafana-data`.

El target de Prometheus debe apuntar al nombre del servicio dentro de Docker:

```yaml
static_configs:
  - targets: ['chirpstack:8070']
```

No debe usarse `localhost:8070` desde el contenedor de Prometheus para acceder
a ChirpStack, porque `localhost` apunta al propio contenedor de Prometheus.

## 9. Variables y secretos

Los valores no sensibles de conexión usan variables del Compose:

```text
MQTT_BROKER_HOST=mosquitto
REDIS_HOST=redis
POSTGRESQL_HOST=postgres
```

Los siguientes valores no deben permanecer con valores de ejemplo en
producción:

- `POSTGRES_PASSWORD`.
- Contraseña del usuario de base de datos `chirpstack`.
- `[api].secret`.
- Usuario y contraseña MQTT.
- Certificados y claves TLS.

Se recomienda utilizar Docker Secrets, un gestor externo de secretos o un
sistema CI/CD con variables protegidas.

## 10. Validación después de cambios

```bash
cd chirpstack-LSCR
docker compose config
docker compose up -d
docker compose ps
docker compose logs --tail=100 chirpstack
docker compose logs --tail=100 chirpstack-gateway-bridge
```

Para probar MQTT:

```bash
mosquitto_sub -h localhost -p 1883 \
  -t 'au915_1/gateway/+/event/#' -v
```

Después de registrar un gateway se debe comprobar la recepción de eventos
`up`, mensajes de estado y la entrega de comandos `down`.

## 12. Healthchecks de Docker

El Compose incluye healthchecks funcionales para los servicios que exponen una
prueba nativa:

| Servicio | Comprobación |
|---|---|
| PostgreSQL | `pg_isready` |
| Redis | `redis-cli ping` |
| Mosquitto | Publicación MQTT de prueba |
| ChirpStack REST API | Solicitud HTTP local |
| Prometheus | Endpoint `/-/ready` |
| Grafana | Endpoint `/api/health` |

El estado se puede consultar con:

```bash
docker compose ps
docker inspect $(docker compose ps -q postgres) --format '{{.State.Health.Status}}'
```

ChirpStack Network Server se valida mediante su endpoint de monitoreo
`/health` en `8070`, pero la imagen `chirpstack:4.11` no incluye una utilidad
HTTP interna para ejecutar ese chequeo desde su propio contenedor. Por ello,
el agente externo debe comprobar:

```bash
curl -fsS http://localhost:8070/health
```

Los Gateway Bridge se deben verificar mediante su conectividad MQTT, actividad
de gateways y, para Basics Station, conexión TCP en el puerto `3001`; un
contenedor `running` por sí solo no demuestra que el gateway esté operativo.

## 11. Auditoría prolongada de uplinks

El script `scripts/audit_uplinks.sh` permite registrar durante varias horas los
eventos de aplicación y evaluar el contador `fCnt` por dispositivo.

Ejemplo para cuatro horas:

```bash
chmod +x scripts/audit_uplinks.sh
./scripts/audit_uplinks.sh 4
```

También se puede indicar un archivo específico:

```bash
./scripts/audit_uplinks.sh 8 logs/auditoria-turno-noche.tsv
```

El archivo generado contiene:

| Campo | Descripción |
|---|---|
| `observed_at` | Hora en que el auditor recibió el mensaje |
| `event_time` | Hora del evento informada por ChirpStack |
| `dev_eui` | Dispositivo auditado |
| `f_cnt` | Contador de uplink del dispositivo |
| `delta` | Diferencia frente al último contador del mismo dispositivo |
| `status` | `FIRST`, `OK`, `GAP`, `DUPLICATE` o `RESET_OR_REWIND` |
| `gateway_ids` | Gateways que recibieron el uplink |
| `deduplication_id` | Identificador de deduplicación de ChirpStack |

Interpretación de `status`:

- `FIRST`: primer uplink observado durante esa ejecución.
- `OK`: contador incrementó exactamente en uno.
- `GAP`: hubo un salto mayor que uno; puede indicar pérdida de paquetes o que el auditor comenzó después de uplinks anteriores.
- `DUPLICATE`: se recibió el mismo `fCnt` consecutivamente.
- `RESET_OR_REWIND`: el contador disminuyó; revisar reinicio del dispositivo, nueva sesión OTAA o restauración de estado.

Los logs se guardan en `logs/`, que está excluido de Git mediante `.gitignore`.
El auditor no modifica ChirpStack ni publica mensajes; únicamente consume el
tópico `application/+/device/+/event/up`.

Para operación continua en este servidor se recomienda usar el auditor
persistente del agente:

```bash
sudo cp agent/chirpstack-uplink-auditor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now chirpstack-uplink-auditor.service
```

Este servicio guarda un archivo JSONL diario en `logs/uplinks/` y mantiene el
último contador de cada dispositivo en `logs/uplinks/state.json`. De esta forma
el análisis continúa correctamente después de reiniciar el proceso. El script
manual anterior sigue siendo útil para una captura puntual independiente.
