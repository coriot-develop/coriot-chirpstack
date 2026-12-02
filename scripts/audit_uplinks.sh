#!/usr/bin/env bash

set -Eeuo pipefail

DURATION_HOURS="${1:-4}"
OUTPUT_FILE="${2:-logs/uplinks-audit-$(date -u +%Y%m%dT%H%M%SZ).tsv}"
COMPOSE_FILE="${COMPOSE_FILE:-chirpstack-LSCR/docker-compose.yml}"
MQTT_TOPIC="${MQTT_TOPIC:-application/+/device/+/event/up}"

if [[ ! "$DURATION_HOURS" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
  echo "Duración inválida: use un número de horas, por ejemplo 4 o 0.5" >&2
  exit 2
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "No se encontró docker en PATH" >&2
  exit 2
fi

if ! command -v jq >/dev/null 2>&1; then
  echo "No se encontró jq en PATH" >&2
  exit 2
fi

mkdir -p "$(dirname "$OUTPUT_FILE")"

if [[ -e "$OUTPUT_FILE" ]]; then
  echo "El archivo ya existe: $OUTPUT_FILE" >&2
  echo "Indique otro archivo como segundo argumento para no sobrescribirlo." >&2
  exit 2
fi

printf 'observed_at\tevent_time\tdev_eui\tf_cnt\tdelta\tstatus\tgateway_ids\tdeduplication_id\n' > "$OUTPUT_FILE"

echo "Escuchando $MQTT_TOPIC durante ${DURATION_HOURS} horas."
echo "Log: $OUTPUT_FILE"
echo "Presione Ctrl-C para finalizar antes."

set +e
timeout --signal=TERM "${DURATION_HOURS}h" \
  docker compose -f "$COMPOSE_FILE" exec -T mosquitto \
  mosquitto_sub -h localhost -p 1883 -q 1 -F '%p' -t "$MQTT_TOPIC" 2>>"${OUTPUT_FILE}.errors.log" \
  | jq -r '[
      (now | todateiso8601),
      (.time // ""),
      (.deviceInfo.devEui // ""),
      (.fCnt // ""),
      ([.rxInfo[]?.gatewayId] | join("|")),
      (.deduplicationId // "")
    ] | @tsv' \
  | awk -F '\t' -v OFS='\t' '
      BEGIN { last["seen"] = 0 }
      NF >= 6 && $3 != "" && $4 != "" {
        dev=$3
        current=$4 + 0
        delta=""
        status="FIRST"

        if (dev in last) {
          delta=current-last[dev]
          if (delta == 0) status="DUPLICATE"
          else if (delta == 1) status="OK"
          else if (delta > 1) status="GAP"
          else status="RESET_OR_REWIND"
        }

        print $1,$2,dev,current,delta,status,$5,$6
        last[dev]=current
      }
    ' >> "$OUTPUT_FILE"
pipeline_status=$?
set -e

if [[ "$pipeline_status" -ne 0 && "$pipeline_status" -ne 124 && "$pipeline_status" -ne 143 ]]; then
  echo "La captura terminó con estado $pipeline_status. Revise ${OUTPUT_FILE}.errors.log" >&2
  exit "$pipeline_status"
fi

printf '%s\n' '--- resumen ---'
awk -F '\t' 'NR > 1 {count[$6]++} END {for (status in count) print status "\t" count[status]}' "$OUTPUT_FILE" | sort
echo "Auditoría finalizada: $OUTPUT_FILE"
