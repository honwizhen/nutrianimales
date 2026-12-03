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

Para leer los tokens con `$env` en los flujos, agregar `GLPI_APP_TOKEN` y `GLPI_USER_TOKEN` al bloque `environment` de `n8n` en el `docker-compose.yml` del Proyecto I (igual que `TELEGRAM_BOT_TOKEN`) y en el `.env` de la raíz.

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
