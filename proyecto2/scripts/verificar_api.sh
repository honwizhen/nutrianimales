#!/usr/bin/env bash
# Verifica que el token de n8n-bot funciona y tiene acceso a Ticket, Change y Problem.
# Uso: bash scripts/verificar_api.sh   (desde la carpeta del proyecto, lee .env)
set -euo pipefail

[ -f .env ] && set -a && . ./.env && set +a
: "${GLPI_URL:?falta GLPI_URL en .env}"
: "${GLPI_USER_TOKEN:?falta GLPI_USER_TOKEN en .env}"
API="${GLPI_URL%/}/apirest.php"
APP=()
[ -n "${GLPI_APP_TOKEN:-}" ] && APP=(-H "App-Token: ${GLPI_APP_TOKEN}")

echo "1. initSession con el token de n8n-bot"
SESSION=$(curl -fsS "${APP[@]}" -H "Authorization: user_token ${GLPI_USER_TOKEN}" \
  "${API}/initSession" | python3 -c 'import sys,json;print(json.load(sys.stdin)["session_token"])')
echo "   OK"
H=(-H "Session-Token: ${SESSION}" "${APP[@]}")

# ITILCategory no se revisa: Technician no puede listar categorias por API (403)
# y N8N no lo necesita, porque envia itilcategories_id directo.
for item in Ticket Change Problem SLA Computer; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "${H[@]}" "${API}/${item}?range=0-0")
  case "$code" in
    200|206) echo "   ${item}: OK (${code})" ;;
    *)       echo "   ${item}: FALLA (${code})"; FAIL=1 ;;
  esac
done

echo "2. Perfil activo"
curl -fsS "${H[@]}" "${API}/getActiveProfile" | python3 -c \
  'import sys,json;p=json.load(sys.stdin)["active_profile"];print("   ",p["name"])'

curl -fsS "${H[@]}" "${API}/killSession" >/dev/null || true
[ -z "${FAIL:-}" ] && echo "Todo OK" || { echo "Hay fallas: revisar permisos del perfil"; exit 1; }
