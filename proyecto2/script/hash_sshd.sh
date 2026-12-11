#!/usr/bin/env bash
# Calcula el SHA-256 de /etc/ssh/sshd_config y lo envía al webhook de N8N
# (Proyecto II, NutriAnimales S.A.). N8N compara contra la línea base,
# consulta GLPI y dispara las alertas C1, C2 y C3.
#
# Uso (como root):
#   hash_sshd.sh              envía el hash actual
#   hash_sshd.sh --baseline   registra el hash actual como línea base en N8N
#
# JSON enviado (contrato del grupo):
#   {"hash_sshd": "<sha256>", "timestamp": "2026-12-10T10:00:00Z", "host": "nutrianimales-srv01"}
# Con --baseline se agrega "registrar_baseline": true.
set -euo pipefail

ENV_FILE="${HASH_SSHD_ENV_FILE:-/etc/hash_sshd.env}"

file_metadata() {
  if stat -c '%u %a' "$1" 2>/dev/null; then
    return
  fi
  stat -f '%u %Lp' "$1"
}

if [[ "${EUID}" -ne 0 ]]; then
  printf 'ERROR: ejecuta este script como root (sudo).\n' >&2
  exit 1
fi

# El archivo de entorno guarda el token del webhook: solo root puede leerlo.
if [[ -e "$ENV_FILE" ]]; then
  if [[ ! -f "$ENV_FILE" || -L "$ENV_FILE" ]]; then
    printf 'ERROR: %s debe ser un archivo regular, no un enlace.\n' "$ENV_FILE" >&2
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
HASH_SSHD_HOST="${HASH_SSHD_HOST:-nutrianimales-srv01}"
HASH_SSHD_LOG_FILE="${HASH_SSHD_LOG_FILE:-/var/log/hash_sshd.log}"
HASH_SSHD_WEBHOOK_URL="${HASH_SSHD_WEBHOOK_URL:-https://localhost:8443/webhook/hash-sshd}"
HASH_SSHD_WEBHOOK_TOKEN="${HASH_SSHD_WEBHOOK_TOKEN:-}"
HASH_SSHD_CURL_CA_CERT="${HASH_SSHD_CURL_CA_CERT:-}"
HASH_SSHD_CURL_CONNECT_TIMEOUT="${HASH_SSHD_CURL_CONNECT_TIMEOUT:-5}"
HASH_SSHD_CURL_MAX_TIME="${HASH_SSHD_CURL_MAX_TIME:-20}"
HASH_SSHD_CURL_RETRIES="${HASH_SSHD_CURL_RETRIES:-3}"
HASH_SSHD_CURL_RETRY_DELAY="${HASH_SSHD_CURL_RETRY_DELAY:-2}"

registrar_baseline=false
case "${1:-}" in
  "") ;;
  --baseline) registrar_baseline=true ;;
  *) printf 'Uso: %s [--baseline]\n' "$0" >&2; exit 2 ;;
esac

log() {
  local nivel=$1; shift
  printf '%s [%s] %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$nivel" "$*" >>"$HASH_SSHD_LOG_FILE" 2>/dev/null || true
}

if [[ -z "$HASH_SSHD_WEBHOOK_TOKEN" ]]; then
  printf 'ERROR: define HASH_SSHD_WEBHOOK_TOKEN en %s.\n' "$ENV_FILE" >&2
  exit 1
fi
if [[ "$HASH_SSHD_WEBHOOK_TOKEN" == *$'\n'* || "$HASH_SSHD_WEBHOOK_TOKEN" == *$'\r'* ]]; then
  printf 'ERROR: HASH_SSHD_WEBHOOK_TOKEN no puede contener saltos de línea.\n' >&2
  exit 1
fi
if [[ ! "$HASH_SSHD_WEBHOOK_URL" =~ ^https?://[^[:space:]]+$ ]]; then
  printf 'ERROR: HASH_SSHD_WEBHOOK_URL no es una URL HTTP(S) válida.\n' >&2
  exit 1
fi
if [[ ! "$HASH_SSHD_HOST" =~ ^[A-Za-z0-9._-]+$ ]]; then
  printf 'ERROR: HASH_SSHD_HOST solo admite letras, números, punto, guion y guion bajo.\n' >&2
  exit 1
fi
for n in "$HASH_SSHD_CURL_CONNECT_TIMEOUT" "$HASH_SSHD_CURL_MAX_TIME" \
         "$HASH_SSHD_CURL_RETRIES" "$HASH_SSHD_CURL_RETRY_DELAY"; do
  if [[ ! "$n" =~ ^[0-9]+$ ]]; then
    printf 'ERROR: los timeouts y reintentos de curl deben ser enteros.\n' >&2
    exit 1
  fi
done
if [[ ! -r "$SSHD_CONFIG_FILE" ]]; then
  printf 'ERROR: no se puede leer %s.\n' "$SSHD_CONFIG_FILE" >&2
  exit 1
fi

if command -v sha256sum >/dev/null 2>&1; then
  hash_sshd=$(sha256sum -- "$SSHD_CONFIG_FILE" | awk '{print $1}')
elif command -v shasum >/dev/null 2>&1; then
  hash_sshd=$(shasum -a 256 -- "$SSHD_CONFIG_FILE" | awk '{print $1}')
else
  printf 'ERROR: se requiere sha256sum o shasum.\n' >&2
  exit 1
fi
if [[ ! "$hash_sshd" =~ ^[0-9a-f]{64}$ ]]; then
  printf 'ERROR: no se pudo calcular un SHA-256 válido.\n' >&2
  exit 1
fi

timestamp=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
if [[ "$registrar_baseline" == true ]]; then
  payload=$(printf '{"hash_sshd":"%s","timestamp":"%s","host":"%s","registrar_baseline":true}' \
    "$hash_sshd" "$timestamp" "$HASH_SSHD_HOST")
else
  payload=$(printf '{"hash_sshd":"%s","timestamp":"%s","host":"%s"}' \
    "$hash_sshd" "$timestamp" "$HASH_SSHD_HOST")
fi

# El token va en un archivo temporal (no en la línea de comandos, visible en ps).
tmp_dir=$(mktemp -d "${TMPDIR:-/tmp}/hash_sshd.XXXXXX")
trap 'rm -rf -- "$tmp_dir"' EXIT
printf 'Authorization: Bearer %s\nContent-Type: application/json\n' \
  "$HASH_SSHD_WEBHOOK_TOKEN" >"$tmp_dir/headers"
chmod 600 "$tmp_dir/headers"

curl_args=()
if [[ -n "$HASH_SSHD_CURL_CA_CERT" ]]; then
  if [[ ! -r "$HASH_SSHD_CURL_CA_CERT" ]]; then
    printf 'ERROR: no se puede leer el certificado CA: %s\n' "$HASH_SSHD_CURL_CA_CERT" >&2
    exit 1
  fi
  curl_args+=(--cacert "$HASH_SSHD_CURL_CA_CERT")
fi

if http_status=$(curl \
  --silent --show-error \
  --connect-timeout "$HASH_SSHD_CURL_CONNECT_TIMEOUT" \
  --max-time "$HASH_SSHD_CURL_MAX_TIME" \
  --retry "$HASH_SSHD_CURL_RETRIES" \
  --retry-delay "$HASH_SSHD_CURL_RETRY_DELAY" \
  --retry-connrefused \
  --header "@$tmp_dir/headers" \
  --data-binary "$payload" \
  --output "$tmp_dir/response" \
  --write-out '%{http_code}' \
  "${curl_args[@]}" \
  "$HASH_SSHD_WEBHOOK_URL"); then
  if [[ "$http_status" != 2* ]]; then
    log ERROR "Webhook respondió HTTP $http_status."
    printf 'ERROR: el webhook respondió HTTP %s: %s\n' "$http_status" "$(head -c 300 "$tmp_dir/response")" >&2
    exit 1
  fi
else
  curl_status=$?
  log ERROR "Falló el POST al webhook (curl exit $curl_status)."
  printf 'ERROR: curl no pudo enviar el evento (código %s).\n' "$curl_status" >&2
  exit "$curl_status"
fi

if [[ "$registrar_baseline" == true ]]; then
  log INFO "Línea base enviada: $hash_sshd (HTTP $http_status)."
  printf '[ok] Línea base registrada en N8N: %s (%s)\n' "$hash_sshd" "$timestamp"
else
  log INFO "Hash enviado: $hash_sshd (HTTP $http_status)."
  printf '[ok] Hash enviado a N8N: %s (%s)\n' "$hash_sshd" "$timestamp"
fi
