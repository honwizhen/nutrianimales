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

Configuración > General > pestaña API:

1. Activar la API REST (la API "legacy" v1, `apirest.php`).
2. Activar "inicio de sesión con credenciales" (solo mientras corre el script del paso 4).
3. Activar "inicio de sesión con token externo".
4. Agregar un cliente de API llamado `n8n`, activo, y regenerar su App-Token. Opcional: limitar el rango de IP a la red del host.
5. Copiar el App-Token a `GLPI_APP_TOKEN` en `.env`.

Comprobar: `http://<IP-del-host>:8090/apirest.php` debe mostrar la documentación de la API.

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
| Usuario | `n8n-bot` con perfil Technician |

Al final imprime los IDs de la categoría y los SLA. Compartirlos con el grupo.

## 5. Token de n8n-bot

1. Administración > Usuarios > `n8n-bot` > regenerar el token de API.
2. Copiarlo a `GLPI_USER_TOKEN` en `.env`.
3. Verificar:

```bash
bash scripts/verificar_api.sh
```

Debe responder OK para Ticket, Change, Problem, ITILCategory, SLA y Computer.

## 6. Cerrar lo temporal

- Desactivar "inicio de sesión con credenciales" en la pestaña API (N8N solo usa tokens).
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
