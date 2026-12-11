# Proyecto II: GLPI para NutriAnimales S.A.

GLPI 11 (imagen oficial `glpi/glpi:11.0.13`) con MariaDB, corriendo en el mismo host que el stack del Proyecto I. Este README cubre la parte de infraestructura: despliegue, API REST, CMDB, SLA y categoría.

## Requisitos

- El host del Proyecto I (Ubuntu con Docker y Docker Compose)
- Python 3 (para `scripts/glpi_setup.py`, solo librería estándar)
- El stack del Proyecto I arriba (GLPI se une a su red `nutrianimales-net`)
- Puerto 8090 libre (8080 lo usa nginx del Proyecto I; se cambia con `GLPI_PORT` en `.env`)

## 1. Levantar GLPI

```bash
cd proyecto2
cp .env.example .env
nano .env                 # GLPI_DB_PASSWORD
docker compose up -d
docker compose logs -f glpi   # esperar a que termine la instalación automática
```

Abrir `http://<IP-del-host>:8090` y entrar con `glpi` / `glpi`.

Si en vez del login aparece el asistente de instalación ("Instalar / Actualizar"), la instalación automática no corrió. Revisar primero que `GLPI_DB_NAME` no esté vacío en `.env`. Luego:

1. Dar permisos al usuario `glpi` en MariaDB (la clave de root sale en `docker compose logs glpi-db | grep "GENERATED ROOT PASSWORD"`):
   ```bash
   docker exec -it nutri_glpi_db mariadb -uroot -p
   ```
   ```sql
   CREATE DATABASE IF NOT EXISTS glpi CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   GRANT ALL PRIVILEGES ON glpi.* TO 'glpi'@'%';
   GRANT SELECT ON mysql.time_zone_name TO 'glpi'@'%';
   FLUSH PRIVILEGES;
   ```
2. En el asistente: servidor `glpi-db`, usuario `glpi`, la clave de `GLPI_DB_PASSWORD`, base de datos existente `glpi`.

Si UFW está activo, abrir el puerto con `sudo ufw allow 8090/tcp`. Esto dispara la alerta H1 del Proyecto I: es un cambio esperado.

## 2. Asegurar las cuentas por defecto

GLPI crea cuatro cuentas con contraseñas conocidas. En Administración > Usuarios:

| Cuenta | Acción |
|---|---|
| glpi | Cambiar contraseña (queda como administrador) |
| tech | Cambiar contraseña o desactivar |
| normal | Desactivar |
| post-only | Desactivar |

## 3. Activar la API REST

Configuración > General > pestaña API (GLPI 11):

1. Activar **Enable API** y **Enable Legacy REST API** → Guardar. Los scripts usan la API legacy (v1). GLPI 11 la muestra como `api.php/v1`; `apirest.php` también responde.
2. Activar **Habilitar las credenciales del login** (solo mientras corre el script del paso 4).
3. Activar **Habilita ingresos con testigos externo** (login con token).
4. **Añadir un cliente del API**: nombre `n8n`, activo, rangos de IP vacíos, marcar **Regenerar** en el token. El cliente "full access from localhost" que trae GLPI no sirve: N8N llega desde la red Docker, no desde 127.0.0.1.
5. Copiar el token de aplicación a `GLPI_APP_TOKEN` en `.env`.

## 4. Cargar categoría, SLA, regla, CMDB y usuario n8n-bot

En `.env`: `GLPI_ADMIN_PASSWORD` (la nueva contraseña de `glpi`) y `N8N_BOT_PASSWORD`.

```bash
python3 scripts/glpi_setup.py --dry-run   # muestra lo que va a crear
python3 scripts/glpi_setup.py
```

El script lee `docker ps` para registrar los contenedores que realmente están corriendo, así que conviene tener arriba el stack del Proyecto I. Se puede correr varias veces: lo que ya existe no se duplica.

Crea:

| Elemento | Detalle |
|---|---|
| Categoría ITIL | `Seguridad > Configuración crítica` (incidentes, problemas y cambios) |
| Nivel de servicio | `NutriAnimales ITSM`, calendario 24/7 |
| SLA (tiempo de resolución) | `SLA Crítico 1h`, `SLA Alta 4h`, `SLA Media 8h`, `SLA Baja 24h` |
| Regla de negocio | Ticket nuevo con la categoría anterior recibe `SLA Crítico 1h` |
| CMDB | Servidor `nutrianimales-srv01` (tipo Servidor) y cada contenedor (tipo Contenedor Docker), vinculados en la pestaña de virtualización del servidor y en el análisis de impacto |
| Usuario | `n8n-bot` con perfil Technician como perfil predeterminado |

Al final imprime los IDs de la categoría y los SLA. Compartirlos con el grupo.

## 5. Token de n8n-bot

1. Administración > Usuarios > `n8n-bot` > regenerar el token de API.
2. Copiarlo a `GLPI_USER_TOKEN` en `.env`.
3. Verificar:

```bash
bash scripts/verificar_api.sh
```

Debe responder OK para Ticket, Change, Problem, SLA y Computer, con perfil activo Technician.

Si el perfil activo sale como Self-Service: Administración > Usuarios > `n8n-bot` > pestaña Usuario > **Perfil predeterminado = Technician** → Guardar.

## 6. Cerrar lo temporal

- Desactivar "Habilitar las credenciales del login" en la pestaña API. N8N solo usa tokens, y así nadie puede usar la API con un usuario y clave (ISO 27001 A.8, control de acceso). Para volver a correr `glpi_setup.py` hay que activarlo de nuevo.
- Borrar `GLPI_ADMIN_PASSWORD` de `.env`.

## Cómo usa N8N la API

N8N está en la misma red Docker (`nutrianimales-net`), así que dentro de N8N la URL es `http://nutri_glpi` (puerto 80 interno). `localhost` no sirve dentro del contenedor.

El Proyecto I tiene `N8N_BLOCK_ENV_ACCESS_IN_NODE=true`, así que los flujos no pueden leer `$env`. Los tokens llegan a N8N como credenciales: se ponen `GLPI_APP_TOKEN` y `GLPI_USER_TOKEN` en el `.env` de la raíz y `scripts/n8n-import.sh` crea las credenciales (sección 7).

```bash
# 1. Abrir sesión
GLPI=http://nutri_glpi   # desde N8N; desde el host: http://localhost:8090
curl -H "App-Token: $GLPI_APP_TOKEN" -H "Authorization: user_token $GLPI_USER_TOKEN" \
  "$GLPI/apirest.php/initSession"
# 2. Crear el incidente (type 1 = incidente; urgency/impact 5 y priority 6 = crítica)
curl -X POST -H "Content-Type: application/json" -H "App-Token: $GLPI_APP_TOKEN" \
  -H "Session-Token: <session_token>" "$GLPI/apirest.php/Ticket" \
  -d '{"input":{"name":"[C1] Cambio en sshd_config - nutrianimales-srv01","content":"Hash detectado: ...","type":1,"itilcategories_id":<ID categoría>,"urgency":5,"impact":5,"priority":6}}'
```

La regla de negocio asigna el SLA al crear el ticket. N8N también puede enviar `"slas_id_ttr": <ID SLA Crítico 1h>` directamente.

## Capturas para el informe (sección 5)

- Configuración > Niveles de servicio > `NutriAnimales ITSM` con los 4 SLA
- Ficha del servidor `nutrianimales-srv01`: pestañas de virtualización y análisis de impacto
- Configuración > General > API con el cliente `n8n` activo
- Administración > Reglas > Reglas de negocio para tickets con la regla del SLA

## 7. Automatización: `hash_sshd.sh`, N8N y alertas C1 a C3

Archivos: `script/hash_sshd.sh` (con `hash_sshd.env.example` y `hash_sshd.cron.example`) y `n8n_workflow.json`.

### Flujo

```
hash_sshd.sh ──POST /webhook/hash-sshd──► N8N ──API REST──► GLPI
  {hash_sshd, timestamp, host}             │
                                           └──────────────► Telegram (C1, C2, C3)
```

| Situación | Qué hace N8N |
|---|---|
| Primer envío o `hash_sshd.sh --baseline` | Guarda el hash como línea base y avisa por Telegram |
| Hash distinto y **sin** Change aprobado | Crea el incidente en GLPI (título del contrato, hash en la descripción, categoría 2, prioridad 6, SLA Crítico 1h) y envía **C1** y **C2** con el número de ticket |
| Hash distinto con Change aprobado | Solo **C1** informativa con el número del Change; no crea incidente |
| Hash distinto y ya hay incidente abierto | Nada (evita duplicados cada 5 minutos) |
| Hash igual a la línea base y hay incidente abierto | Registra una solución, cierra el incidente (estado 6) y avisa por Telegram |
| Cada 5 minutos | Busca incidentes con prioridad 6 abiertos más de `c3_umbral_minutos` (o con el SLA vencido), envía **C3** una vez por incidente y agrega un seguimiento en GLPI |

**Change aprobado (C2):** un Change cuyo título contiene `sshd_config`, con validación global `3` (aprobada) y que no esté resuelto, cerrado, rechazado ni cancelado. Los Changes de ensayos anteriores hay que cerrarlos, si no, C2 no se dispara.

**Línea base:** vive en los datos estáticos del flujo, que N8N solo guarda con el flujo **activo**, no con "Execute workflow".

**Valores del contrato** (URL de GLPI, categoría, SLA, título, umbral de C3, chat de Telegram): nodo **Configuración** del flujo.

### Instalación

1. En el `.env` de la raíz: `GLPI_APP_TOKEN` y `GLPI_USER_TOKEN` (pasos 3 y 5) y `HASH_SSHD_WEBHOOK_TOKEN` (`openssl rand -hex 24`).
2. Importar credenciales y flujos (crea las credenciales `Webhook hash_sshd`, `GLPI n8n-bot (login)` y `GLPI App-Token`, importa `proyecto2/n8n_workflow.json` y lo activa):
   ```bash
   bash scripts/n8n-import.sh
   ```
3. Instalar el script en el host:
   ```bash
   sudo cp proyecto2/script/hash_sshd.env.example /etc/hash_sshd.env
   sudo nano /etc/hash_sshd.env      # token del paso 1 y ruta de nginx/certs/server.crt
   sudo chown root:root /etc/hash_sshd.env && sudo chmod 600 /etc/hash_sshd.env
   sudo chmod 755 proyecto2/script/hash_sshd.sh
   ```
4. Registrar la línea base: `sudo proyecto2/script/hash_sshd.sh --baseline`.
5. Opcional, para que corra solo: copiar `hash_sshd.cron.example` a `/etc/cron.d/hash_sshd` con la ruta real.

### Prueba (estudio de caso)

```bash
sudo proyecto2/script/hash_sshd.sh --baseline                      # 1. línea base
sudo cp /etc/ssh/sshd_config /root/sshd_config.bak
echo "PermitRootLogin yes" | sudo tee -a /etc/ssh/sshd_config      # 2. cambio no autorizado
sudo proyecto2/script/hash_sshd.sh                                  # 3. C1 + C2 + incidente
#  4. crear y aprobar el Change "Revertir cambio en sshd_config" en GLPI
sudo cp /root/sshd_config.bak /etc/ssh/sshd_config                  #    revertir
sudo proyecto2/script/hash_sshd.sh                                  # 5. cierre automático
```

Para C3 sin esperar una hora: en el nodo **Configuración** poner `c3_umbral_minutos: 5`, guardar, dejar un incidente crítico abierto y esperar la siguiente ejecución programada. Después volver a 60.

### Problemas comunes

- **HTTP 403 en el script:** el token de `/etc/hash_sshd.env` no coincide con `HASH_SSHD_WEBHOOK_TOKEN` del `.env`. Si se cambia, volver a correr `scripts/n8n-import.sh`.
- **HTTP 404 en el script:** el flujo no está activo.
- **`ERROR_SESSION_TOKEN_INVALID` o 401 en N8N:** revisar los tokens de GLPI (`bash proyecto2/scripts/verificar_api.sh`).
- **El incidente queda "Resuelto" y no "Cerrado":** el perfil de `n8n-bot` necesita el derecho de cerrar tickets (Administración > Perfiles > Technician > Asistencia > Ticket).

### Capturas para el informe (sección 6)

- El flujo completo abierto en el editor de N8N
- Telegram: C1, C2 y C3, con hora y número de ticket
- El incidente creado por N8N: descripción con el hash, prioridad, pestaña SLA
- El historial del incidente mostrando la solución y el cierre hechos por `n8n-bot`
- Una ejecución exitosa del flujo (pestaña Executions)
