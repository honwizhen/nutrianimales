# Monitoreo de integridad de `sshd_config`

## Instalación del script en el host monitoreado

El script debe ejecutarse como `root`: guarda su línea base en un archivo root-only
con permisos `600` y registra actividad en `/var/log/hash_sshd.log`.

```bash
sudo install -d -o root -g root -m 700 /var/lib/hash_sshd
sudo install -o root -g root -m 600 script/hash_sshd.env.example /etc/hash_sshd.env
sudoedit /etc/hash_sshd.env
sudo /ruta/al/repositorio/script/hash_sshd.sh --init
sudo stat -c '%U %a %n' /var/lib/hash_sshd/sshd_config.sha256 /var/log/hash_sshd.log
```

Reemplaza la URL y el token de ejemplo. La credencial de autenticación del Webhook
en n8n debe usar `Authorization` con el valor `Bearer <mismo token>`. Si n8n usa una
CA privada, configura `HASH_SSHD_CURL_CA_CERT`; no uses `curl -k`.

La primera ejecución sin `--init` crea la línea base si no existe. Las siguientes
no la reemplazan. `--init` la regenera deliberadamente. El hash base permanece en
el host y no se envía en el payload. El evento contiene `hostname`, `archivo`,
`hash_actual` y `timestamp` en UTC ISO-8601.

El Webhook responde al terminar el flujo: un evento sin cambio obtiene HTTP 200;
los errores durante GLPI/Telegram no se confirman como aceptados inmediatamente.

## Cron

Edita `script/hash_sshd.cron.example`: sustituye `/ruta/al/repositorio` por la ruta
real. Para `/etc/cron.d/`, instala el archivo con propietario root y modo `644`:

```bash
sudo install -o root -g root -m 644 script/hash_sshd.cron.example /etc/cron.d/hash_sshd
```

Alternativamente, para el crontab del usuario root, ejecuta `sudo crontab -e` y
añade la misma periodicidad sin el campo `root`:

```cron
*/5 * * * * /ruta/al/repositorio/script/hash_sshd.sh
```

El intervalo se modifica cambiando `*/5`. El archivo de entorno se carga desde
`/etc/hash_sshd.env`; debe ser un archivo regular root-owned con modo `600`.
Las fallas de red se reintentan con límites configurables y se registran en el log.

## Baseline de n8n

El workflow mantiene el último hash autorizado en static data de n8n. Para la
primera comparación, establece `SSHD_BASELINE_SHA256` en el `.env` del proyecto
con el hash inicial del host y reinicia n8n:

```bash
sudo sha256sum /etc/ssh/sshd_config
```

Cuando un Change aprobado permite modificar
el archivo, el workflow actualiza su baseline al hash recibido. En modo de prueba,
el payload puede incluir `hash_base_prueba` sin tocar el baseline de producción.

Para un recorrido del script al webhook sin GLPI, activa temporalmente
`HASH_SSHD_TEST_MODE=true` en `/etc/hash_sshd.env`. Antes, configura
`SSHD_BASELINE_SHA256` con el hash que n8n debe considerar baseline. En prueba, el
script añade `modo_prueba` y campos mock; en operación normal no envía esos campos.
El script nunca envía el hash base.

### Recorrido de prueba completo sin GLPI

1. Crea una copia de prueba del archivo y calcula su hash inicial:

   ```bash
   sudo cp /etc/ssh/sshd_config /tmp/sshd_config.hash-test
   sudo sha256sum /tmp/sshd_config.hash-test
   ```

2. Pon ese SHA-256 en `SSHD_BASELINE_SHA256` del `.env` del proyecto y reinicia
   n8n para que el workflow lo reciba. En `/etc/hash_sshd.env`, cambia
   `SSHD_CONFIG_FILE` a `/tmp/sshd_config.hash-test`, usa un archivo de baseline
   de prueba distinto y establece `HASH_SSHD_TEST_MODE=true`.
3. Inicializa la línea base aislada y modifica solo la copia:

   ```bash
   sudo /ruta/al/repositorio/script/hash_sshd.sh --init
   printf '\n# prueba temporal de integridad\n' | sudo tee -a /tmp/sshd_config.hash-test >/dev/null
   sudo /ruta/al/repositorio/script/hash_sshd.sh
   ```

   El segundo POST atraviesa script → Webhook → comparación → Telegram sin
   consultar GLPI. `HASH_SSHD_TEST_CHANGE_APPROVED=false` genera C1; ponlo en
   `true` para generar C2. El modo de prueba no cambia el baseline de producción
   ni registra un Incidente real.
4. Después de la prueba, desactiva `HASH_SSHD_TEST_MODE`, restaura en
   `/etc/hash_sshd.env` las rutas reales y elimina solo la copia de prueba nombrada.
   No ejecutes `--init` sobre el baseline de producción como parte de esta prueba.

Para validar únicamente el Webhook/comparación/Telegram, usa los disparadores
manuales descritos en [docs/telegram/README.md](../telegram/README.md).

## Contrato GLPI pendiente

No se encontró en el repositorio un contrato GLPI ni una especificación de su
instancia. Antes de probar los nodos GLPI, completa en n8n los placeholders
`<NOMBRE_CONTRATO_PENDIENTE>`: nombres de campos, entidades Change/Ticket,
estados de aprobación/abierto/cierre, categoría crítica, filtros de host/archivo
y ventana vigente, endpoints, métodos HTTP de consulta/creación/cierre, mecanismo
de autenticación, estructura de respuesta y patrón de URL de la interfaz. GET,
POST, PATCH y el tipo genérico de credencial visibles en el workflow son
provisionales: confírmalos con la instancia/contrato. Asigna las credenciales GLPI
desde la sección Credentials de n8n; no escribas tokens en el workflow ni en este
repositorio. Los nodos GLPI no podrán operar hasta completar esos datos con el
contrato real.

Supuesto operativo: esta configuración inicializa un baseline global para un
host/archivo monitoreado. Para varios hosts, configura un baseline independiente
por host/archivo antes de activar sus eventos; no reutilices un hash entre hosts.
