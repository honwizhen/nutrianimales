#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${HASH_SSHD_ENV_FILE:-/etc/hash_sshd.env}"
file_metadata() {
  if stat -c '%u %a' "$1" 2>/dev/null; then
    return
  fi
  stat -f '%u %Lp' "$1"
}

if [[ "${EUID}" -ne 0 ]]; then
  printf 'ERROR: ejecuta este script como root.\n' >&2
  exit 1
fi

if [[ -e "$ENV_FILE" ]]; then
  if [[ ! -f "$ENV_FILE" || -L "$ENV_FILE" ]]; then
    printf 'ERROR: el archivo de entorno debe ser un archivo regular, no un enlace: %s\n' "$ENV_FILE" >&2
    exit 1
  fi
  read -r env_owner env_mode <<<"$(file_metadata "$ENV_FILE")"
  if [[ "$env_owner" != 0 || "$env_mode" != 600 ]]; then
    printf 'ERROR: %s debe pertenecer a root y tener permisos 600.\n' "$ENV_FILE" >&2
    exit 1
  fi
  set -a
  # shellcheck source=/dev/null
  . "$ENV_FILE"
  set +a
fi

SSHD_CONFIG_FILE="${SSHD_CONFIG_FILE:-/etc/ssh/sshd_config}"
SSHD_BASELINE_FILE="${SSHD_BASELINE_FILE:-/var/lib/hash_sshd/sshd_config.sha256}"
HASH_SSHD_LOG_FILE="${HASH_SSHD_LOG_FILE:-/var/log/hash_sshd.log}"
HASH_SSHD_WEBHOOK_URL="${HASH_SSHD_WEBHOOK_URL:-}"
HASH_SSHD_WEBHOOK_TOKEN="${HASH_SSHD_WEBHOOK_TOKEN:-}"
HASH_SSHD_CURL_CA_CERT="${HASH_SSHD_CURL_CA_CERT:-}"
HASH_SSHD_CURL_CONNECT_TIMEOUT="${HASH_SSHD_CURL_CONNECT_TIMEOUT:-5}"
HASH_SSHD_CURL_MAX_TIME="${HASH_SSHD_CURL_MAX_TIME:-20}"
HASH_SSHD_CURL_RETRIES="${HASH_SSHD_CURL_RETRIES:-3}"
HASH_SSHD_CURL_RETRY_DELAY="${HASH_SSHD_CURL_RETRY_DELAY:-2}"
HASH_SSHD_ENVIRONMENT="${HASH_SSHD_ENVIRONMENT:-production}"
HASH_SSHD_TEST_MODE="${HASH_SSHD_TEST_MODE:-false}"
HASH_SSHD_TEST_CHANGE_APPROVED="${HASH_SSHD_TEST_CHANGE_APPROVED:-false}"

usage() {
  printf 'Uso: %s [--init]\n' "$0" >&2
}

if [[ "$#" -gt 1 ]] || { [[ "$#" -eq 1 ]] && [[ "$1" != "--init" ]]; }; then
  usage
  exit 2
fi
initialize_baseline=false
if [[ "$#" -eq 1 ]]; then
  initialize_baseline=true
fi

if [[ ! -r "$SSHD_CONFIG_FILE" ]]; then
  printf 'ERROR: no se puede leer el archivo de configuración: %s\n' "$SSHD_CONFIG_FILE" >&2
  exit 1
fi
if [[ -z "$HASH_SSHD_WEBHOOK_URL" || -z "$HASH_SSHD_WEBHOOK_TOKEN" ]]; then
  printf 'ERROR: define HASH_SSHD_WEBHOOK_URL y HASH_SSHD_WEBHOOK_TOKEN en el entorno seguro.\n' >&2
  exit 1
fi
if [[ ! "$HASH_SSHD_WEBHOOK_URL" =~ ^https?://[^[:space:]]+$ ]]; then
  printf 'ERROR: HASH_SSHD_WEBHOOK_URL debe ser una URL HTTP(S) válida.\n' >&2
  exit 1
fi
if [[ "$HASH_SSHD_WEBHOOK_TOKEN" == *$'\n'* || "$HASH_SSHD_WEBHOOK_TOKEN" == *$'\r'* ]]; then
  printf 'ERROR: HASH_SSHD_WEBHOOK_TOKEN no puede contener saltos de línea.\n' >&2
  exit 1
fi
for value in \
  "$HASH_SSHD_CURL_CONNECT_TIMEOUT" \
  "$HASH_SSHD_CURL_MAX_TIME" \
  "$HASH_SSHD_CURL_RETRIES" \
  "$HASH_SSHD_CURL_RETRY_DELAY"; do
  if [[ ! "$value" =~ ^[0-9]+$ ]]; then
    printf 'ERROR: los timeouts y reintentos de curl deben ser enteros no negativos.\n' >&2
    exit 1
  fi
done
if [[ "$HASH_SSHD_TEST_MODE" != true && "$HASH_SSHD_TEST_MODE" != false ]] \
  || [[ "$HASH_SSHD_TEST_CHANGE_APPROVED" != true && "$HASH_SSHD_TEST_CHANGE_APPROVED" != false ]]; then
  printf 'ERROR: HASH_SSHD_TEST_MODE y HASH_SSHD_TEST_CHANGE_APPROVED solo aceptan true o false.\n' >&2
  exit 1
fi
if [[ "$HASH_SSHD_ENVIRONMENT" != production && "$HASH_SSHD_ENVIRONMENT" != test ]]; then
  printf 'ERROR: HASH_SSHD_ENVIRONMENT solo acepta production o test.\n' >&2
  exit 1
fi

log() {
  local level=$1
  shift
  printf '%s [%s] %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$level" "$*" >>"$HASH_SSHD_LOG_FILE"
}

log_dir=$(dirname "$HASH_SSHD_LOG_FILE")
if [[ ! -d "$log_dir" ]]; then
  printf 'ERROR: el directorio del log no existe: %s\n' "$log_dir" >&2
  exit 1
fi
if [[ ! -e "$HASH_SSHD_LOG_FILE" ]]; then
  install -o root -g root -m 600 /dev/null "$HASH_SSHD_LOG_FILE"
fi
chown root:root "$HASH_SSHD_LOG_FILE"
chmod 600 "$HASH_SSHD_LOG_FILE"

baseline_dir=$(dirname "$SSHD_BASELINE_FILE")
mkdir -p "$baseline_dir"
chown root:root "$baseline_dir"
chmod 700 "$baseline_dir"
if [[ -L "$SSHD_BASELINE_FILE" || ( -e "$SSHD_BASELINE_FILE" && ! -f "$SSHD_BASELINE_FILE" ) ]]; then
  printf 'ERROR: la línea base debe ser un archivo regular y no puede ser un enlace.\n' >&2
  exit 1
fi

if command -v sha256sum >/dev/null 2>&1; then
  hash_actual=$(sha256sum -- "$SSHD_CONFIG_FILE" | awk '{print $1}')
elif command -v shasum >/dev/null 2>&1; then
  hash_actual=$(shasum -a 256 "$SSHD_CONFIG_FILE" | awk '{print $1}')
else
  printf 'ERROR: se requiere sha256sum o shasum.\n' >&2
  exit 1
fi
if [[ ! "$hash_actual" =~ ^[[:xdigit:]]{64}$ ]]; then
  printf 'ERROR: no se pudo calcular un hash SHA-256 válido.\n' >&2
  exit 1
fi

if [[ -e "$SSHD_BASELINE_FILE" && "$initialize_baseline" != true ]]; then
  if [[ ! -f "$SSHD_BASELINE_FILE" || -L "$SSHD_BASELINE_FILE" ]]; then
    printf 'ERROR: la línea base debe ser un archivo regular, no un enlace.\n' >&2
    exit 1
  fi
  read -r baseline_owner baseline_mode <<<"$(file_metadata "$SSHD_BASELINE_FILE")"
  if [[ "$baseline_owner" != 0 || "$baseline_mode" != 600 ]]; then
    printf 'ERROR: %s debe pertenecer a root y tener permisos 600.\n' "$SSHD_BASELINE_FILE" >&2
    exit 1
  fi
  baseline_hash=$(<"$SSHD_BASELINE_FILE")
  if [[ ! "$baseline_hash" =~ ^[[:xdigit:]]{64}$ ]]; then
    printf 'ERROR: la línea base existente no contiene un SHA-256 válido.\n' >&2
    exit 1
  fi
else
  baseline_tmp=$(mktemp "${baseline_dir}/.sshd-baseline.XXXXXX")
  trap 'rm -f -- "${baseline_tmp:-}"' EXIT
  printf '%s\n' "$hash_actual" >"$baseline_tmp"
  chown root:root "$baseline_tmp"
  chmod 600 "$baseline_tmp"
  mv -f -- "$baseline_tmp" "$SSHD_BASELINE_FILE"
  baseline_hash=$hash_actual
  if [[ "$initialize_baseline" == true ]]; then
    log INFO "Línea base regenerada para $SSHD_CONFIG_FILE."
  else
    log INFO "Línea base inicial guardada para $SSHD_CONFIG_FILE."
  fi
fi

hostname_value=$(hostname -f 2>/dev/null || hostname)
timestamp=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
json_escape() {
  local value=$1
  value=${value//\\/\\\\}
  value=${value//\"/\\\"}
  value=${value//$'\b'/\\b}
  value=${value//$'\f'/\\f}
  value=${value//$'\n'/\\n}
  value=${value//$'\r'/\\r}
  value=${value//$'\t'/\\t}
  printf '%s' "$value"
}
payload=$(printf '{"hostname":"%s","archivo":"%s","hash_actual":"%s","timestamp":"%s"}' \
  "$(json_escape "$hostname_value")" \
  "$(json_escape "$SSHD_CONFIG_FILE")" \
  "$hash_actual" \
  "$(json_escape "$timestamp")")
if [[ "$HASH_SSHD_ENVIRONMENT" == test && "$HASH_SSHD_TEST_MODE" == true ]]; then
  payload=${payload%?}
  payload+=$(printf ',"modo_prueba":true,"mock_change_aprobado":%s,"mock_change_id":"DEMO-CHANGE-C2","mock_ticket_id":"DEMO-TICKET-C1"}' \
    "$HASH_SSHD_TEST_CHANGE_APPROVED")
fi

tmp_dir=$(mktemp -d "${TMPDIR:-/tmp}/hash_sshd.XXXXXX")
trap 'rm -rf -- "$tmp_dir"; rm -f -- "${baseline_tmp:-}"' EXIT
printf 'Authorization: Bearer %s\nContent-Type: application/json\n' \
  "$HASH_SSHD_WEBHOOK_TOKEN" >"$tmp_dir/headers"
printf '%s\n' "$payload" >"$tmp_dir/payload.json"
response_args=()
if [[ -n "$HASH_SSHD_CURL_CA_CERT" ]]; then
  if [[ ! -r "$HASH_SSHD_CURL_CA_CERT" ]]; then
    printf 'ERROR: no se puede leer el certificado CA: %s\n' "$HASH_SSHD_CURL_CA_CERT" >&2
    exit 1
  fi
  response_args+=(--cacert "$HASH_SSHD_CURL_CA_CERT")
fi

if http_status=$(curl \
  --silent --show-error --fail \
  --connect-timeout "$HASH_SSHD_CURL_CONNECT_TIMEOUT" \
  --max-time "$HASH_SSHD_CURL_MAX_TIME" \
  --retry "$HASH_SSHD_CURL_RETRIES" \
  --retry-delay "$HASH_SSHD_CURL_RETRY_DELAY" \
  --retry-connrefused --retry-all-errors \
  --header "@$tmp_dir/headers" \
  --data-binary "@$tmp_dir/payload.json" \
  --output "$tmp_dir/response" \
  --write-out '%{http_code}' \
  "${response_args[@]}" \
  "$HASH_SSHD_WEBHOOK_URL"); then
  if [[ "$http_status" != 2* ]]; then
    log ERROR "Webhook respondió HTTP $http_status."
    printf 'ERROR: el webhook respondió HTTP %s.\n' "$http_status" >&2
    exit 1
  fi
  log INFO "POST enviado para $SSHD_CONFIG_FILE (hash ${hash_actual:0:12}, HTTP $http_status)."
else
  curl_status=$?
  log ERROR "Falló el POST al webhook (curl exit $curl_status)."
  printf 'ERROR: curl no pudo enviar el evento (código %s); revisa %s.\n' \
    "$curl_status" "$HASH_SSHD_LOG_FILE" >&2
  exit "$curl_status"
fi
