# Registro del primer commit

## Proyecto

Este repositorio contiene el despliegue Docker Compose de ChirpStack para la
infraestructura LoRaWAN de CORIOTLAB.

## Contenido inicial

- ChirpStack Network Server v4.
- PostgreSQL y Redis para persistencia y estado.
- Mosquitto como broker MQTT.
- ChirpStack Gateway Bridge para UDP y Basics Station.
- API REST de ChirpStack.
- Prometheus y Grafana para observabilidad.
- Configuraciones regionales LoRaWAN y scripts de instalación.

## Validación inicial

Se verificó que la configuración se puede interpretar con:

```bash
cd chirpstack-LSCR
docker compose config
```

## Notas

Este commit establece la línea base del despliegue. Antes de usarlo en
producción deben revisarse las credenciales, el acceso anónimo a MQTT, la
exposición pública de los servicios y la configuración de TLS.
