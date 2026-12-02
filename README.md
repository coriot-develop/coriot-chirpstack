# CORIOTLAB ChirpStack

## 1. Descripción general

Este repositorio contiene el despliegue containerizado de ChirpStack v4 para la infraestructura LoRaWAN de CORIOTLAB.

El sistema permite registrar gateways y dispositivos LoRaWAN, procesar mensajes uplink y downlink, administrar aplicaciones y dispositivos, y exponer la información mediante la interfaz web, gRPC, REST y MQTT.

La definición principal se encuentra en [`chirpstack-LSCR/docker-compose.yml`](chirpstack-LSCR/docker-compose.yml).

## 2. Acceso a producción

Los accesos dependen de la red y del proxy configurado en cada ambiente. La instalación local expone:

| Servicio | URL o puerto | Uso |
|---|---:|---|
| ChirpStack | `http://<host>:8080` | Interfaz y API gRPC |
| REST API | `http://<host>:8090` | API REST |
| Grafana | `http://<host>:3000` | Dashboards |
| Prometheus | `http://<host>:9090` | Métricas |
| MQTT | `<host>:1883` | Mensajería MQTT |
| Semtech UDP | `<host>:1700/udp` | Gateways UDP |
| Basics Station | `<host>:3001` | Gateways Basics Station |

En producción se recomienda usar DNS y HTTPS. No se deben publicar directamente en Internet MQTT, PostgreSQL, Redis ni las métricas sin controles de red y autenticación.

## 3. Funcionalidades implementadas

- Administración de gateways LoRaWAN.
- Gestión de dispositivos, aplicaciones y perfiles.
- Activación OTAA y ABP.
- Procesamiento uplink y downlink.
- Integración MQTT con JSON y Protobuf.
- Soporte para Semtech UDP y Basics Station.
- Configuración de múltiples regiones LoRaWAN.
- Persistencia en PostgreSQL y estado en Redis.
- API REST y gRPC.
- Métricas con Prometheus y dashboards con Grafana.

## 4. Capturas de la aplicación

Las capturas deben almacenarse en `docs/images/`:

```text
docs/images/
├── chirpstack-dashboard.png
├── gateways.png
├── applications.png
└── grafana-dashboard.png
```

Ejemplo:

```markdown
![Panel principal de ChirpStack](docs/images/chirpstack-dashboard.png)
![Dashboard de Grafana](docs/images/grafana-dashboard.png)
```

## 5. Arquitectura del sistema

```mermaid
flowchart LR
    GW[Gateway LoRaWAN]
    UDP[Gateway Bridge UDP]
    BS[Gateway Bridge Basics Station]
    MQTT[(Mosquitto MQTT)]
    CS[ChirpStack Network Server]
    API[REST API / gRPC]
    PG[(PostgreSQL)]
    REDIS[(Redis)]
    PROM[Prometheus]
    GRAF[Grafana]
    APP[Aplicaciones externas]

    GW -->|Semtech UDP| UDP
    GW -->|Basics Station| BS
    UDP --> MQTT
    BS --> MQTT
    MQTT <--> CS
    CS --> PG
    CS --> REDIS
    CS --> API
    API --> APP
    CS -->|métricas| PROM
    PROM --> GRAF
```

Los datos persistentes se almacenan en los volúmenes `postgresqldata`, `redisdata` y `grafana-data`.

## 6. Stack tecnológico

| Componente | Tecnología |
|---|---|
| Network Server | ChirpStack `4.11` |
| Gateway Bridge | ChirpStack Gateway Bridge v4 |
| Base de datos | PostgreSQL 14 Alpine |
| Caché/estado | Redis 7 Alpine |
| Broker | Eclipse Mosquitto 2 |
| API REST | ChirpStack REST API v4 |
| Métricas | Prometheus |
| Dashboards | Grafana |
| Orquestación | Docker Compose |

## 7. Protocolo de comunicación MQTT

Para la región activa `au915_1`, los tópicos principales son:

```text
au915_1/gateway/<gateway_id>/event/<event_type>
au915_1/gateway/<gateway_id>/state/<state_type>
au915_1/gateway/<gateway_id>/command/<command_type>
```

Ejemplos:

```text
au915_1/gateway/<gateway_id>/event/up
au915_1/gateway/<gateway_id>/state/stats
au915_1/gateway/<gateway_id>/command/down
```

La configuración está en:

- [`chirpstack.toml`](chirpstack-LSCR/configuration/chirpstack/chirpstack.toml)
- [`chirpstack-gateway-bridge.toml`](chirpstack-LSCR/configuration/chirpstack-gateway-bridge/chirpstack-gateway-bridge.toml)
- [`docker-compose.yml`](chirpstack-LSCR/docker-compose.yml)

La guía detallada de regiones, MQTT, Gateway Bridge, PostgreSQL, Redis,
métricas y secretos está en [`docs/configuration.md`](docs/configuration.md).

En producción deben configurarse credenciales MQTT y ACLs. No se recomienda `allow_anonymous true` fuera de pruebas aisladas.

## 8. Instalación y despliegue

### Requisitos

- Linux con Docker Engine y Docker Compose plugin.
- Acceso a los puertos necesarios para gateways y administración.
- DNS y TLS para producción.

### Inicio

```bash
cd chirpstack-LSCR
docker compose config
docker compose up -d
docker compose ps
```

### Logs y detención

```bash
docker compose logs -f chirpstack
docker compose logs -f chirpstack-gateway-bridge
docker compose down
```

`docker compose down -v` elimina los volúmenes y los datos persistentes; usarlo únicamente después de confirmar un respaldo.

Scripts auxiliares:

- [`instalar-docker.sh`](instalar-docker.sh)
- [`instalar-chirpstack.sh`](instalar-chirpstack.sh)
- [`instalar_database.sh`](instalar_database.sh)
- [`instalar_glances_autostart.sh`](instalar_glances_autostart.sh)

## 9. Documentación de la API

- **gRPC:** puerto `8080`.
- **REST:** servicio `chirpstack-rest-api`, puerto `8090`.

Prueba local básica:

```bash
curl -I http://localhost:8080
curl -I http://localhost:8090
```

Referencias oficiales:

- [ChirpStack API gRPC](https://www.chirpstack.io/docs/chirpstack/api/grpc.html)
- [ChirpStack API REST](https://www.chirpstack.io/docs/chirpstack/api/rest.html)

## 10. Seguridad y gestión de acceso

Antes de producción:

- Cambiar el secreto de ChirpStack y las credenciales de PostgreSQL.
- Desactivar el acceso anónimo de Mosquitto y configurar ACLs.
- Activar TLS para interfaces externas.
- Restringir puertos de administración con firewall o proxy.
- Evitar ejecutar ChirpStack como `root`.
- Fijar versiones exactas de imágenes Docker.
- Mantener copias de seguridad de PostgreSQL.
- No incluir `.env`, tokens o certificados privados en Git.

Se recomienda usar Docker Secrets, un gestor de secretos o variables protegidas del entorno.

## 11. Pruebas y validación

```bash
cd chirpstack-LSCR
docker compose config
docker compose ps
docker compose logs --tail=100 chirpstack
```

Para observar eventos MQTT en pruebas:

```bash
mosquitto_sub -h localhost -p 1883 -t 'au915_1/gateway/+/event/#' -v
```

La validación funcional debe incluir registro de un gateway, recepción de un uplink, generación de un downlink y confirmación de persistencia.

## 12. Autores y licencia

### Autores

- Juan Morales — CORIOTLAB

### Licencia

La configuración incluida se distribuye bajo la licencia indicada en [`chirpstack-LSCR/LICENSE`](chirpstack-LSCR/LICENSE). ChirpStack y sus componentes conservan sus respectivas licencias upstream.

### Repositorio

[https://github.com/coriot-develop/coriot-chirpstack](https://github.com/coriot-develop/coriot-chirpstack)
