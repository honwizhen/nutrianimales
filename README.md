# NutriAnimales S.A. - Monitoreo, seguridad y hardening

BCD 9220 Seguridad de sistemas digitales, Lead University, III cuatrimestre 2026.

Stack: PostgreSQL 16, N8N, pgAdmin, Nginx (HTTPS), Loki y Grafana Alloy, todo en Docker Compose sobre la red aislada `nutrianimales-net`.

## Requisitos

- Ubuntu 22.04 o 24.04 con Docker Engine, Docker Compose v2, OpenSSL, Python 3, UFW y rsyslog.
- Docker Desktop no sirve: la alerta H1 necesita el UFW y los logs del host Linux.
- Puertos 8080 y 8443 libres.

## Levantar el sistema (menos de 5 minutos)

```bash
git clone https://github.com/honwizhen/nutrianimales.git && cd nutrianimales
chmod +x scripts/*.sh script/*.sh
./scripts/setup.sh          # .env con contrasenas aleatorias, volumenes chmod 700, certificados
nano .env                   # agregar GROQ_API_KEY, TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID
docker compose up -d
docker compose ps           # 6 servicios en "running"; solo nginx publica puertos
./scripts/n8n-import.sh     # credenciales y workflows de n8n/workflows
```

Preparar el host para H1 (una sola vez):

```bash
sudo ufw allow OpenSSH && sudo ufw enable
sudo ufw logging medium     # registra conexiones permitidas en /var/log/ufw.log
```

Accesos:

| Servicio | URL |
|---|---|
| N8N | https://localhost:8443/ |
| pgAdmin | https://localhost:8443/pgadmin/ |
| PostgreSQL | sin puerto. Desde pgAdmin: host `postgres`, puerto 5432, SSL mode `require` |

Los certificados son autofirmados; el navegador muestra una advertencia la primera vez.

## Estructura

```
docker-compose.yml        6 servicios en nutrianimales-net
.env.example              variables sin valores reales (.env esta en .gitignore)
nginx/nginx.conf          TLS 1.2/1.3, redireccion 8080 -> 8443, headers de seguridad
postgres/conf/            postgresql.conf y pg_hba.conf (montados como directorio, vigilados por H2)
postgres/init/            se ejecuta una vez al crear el volumen:
  01-extensions.sql         pg_stat_statements
  02-schema.sql             12 tablas de la seccion 11
  03-seed.sql               registros minimos (3 plantas, 50 productos, 1200 ventas, ...)
  04-auditoria.sql          fn_auditoria() y triggers en lotes_produccion, ventas, clientes, productos
  05-roles.sh               agente_ia (solo SELECT) y RBAC: rol_gerente, rol_ti, rol_auditor
  06-baseline.sql           pg_settings_baseline, fn_h5_desviaciones(), hashes MD5 para H2
loki/loki-config.yaml     almacenamiento local, retencion 30 dias
alloy/config.alloy        envia /var/log/ufw.log y /var/log/auth.log a Loki
n8n/workflows/            H1_ufw.json, H2_hash_config.json, sshd_integrity_glpi.json
scripts/                  setup.sh, gen-certs.sh, n8n-import.sh, verify.sh, carga_pgbench.sh, reporte_pgbadger.sh
script/                   hash_sshd.sh, hash_sshd.env.example, hash_sshd.cron.example
docs/telegram/            plantillas y pasos de captura C1.png, C2.png, C3.png
docs/sshd-integrity/      instalación, cron y placeholders GLPI pendientes
```

## Hardening: 12 puntos (seccion 10)

`./scripts/verify.sh` imprime la evidencia de todos los puntos; `./scripts/verify.sh 7` solo la del punto 7. Una captura por bloque.

| # | Medida | Implementacion | Evidencia esperada |
|---|---|---|---|
| 1 | Usuario no-root | `user: "1000:1000"` en n8n y pgadmin | `whoami` no es root |
| 2 | `.env` protegido | chmod 600 en setup.sh, `.env` en .gitignore | `-rw-------` |
| 3 | Red aislada | `nutrianimales-net` (bridge) | `docker network inspect` |
| 4 | Postgres sin puerto | servicio sin `ports:` | `docker compose ps`: solo nginx con 8080/8443 |
| 5 | scram-sha-256 | `POSTGRES_INITDB_ARGS`, `password_encryption`, pg_hba | `scram-sha-256` |
| 6 | SSL en Postgres | `ssl = on`, TLS 1.2 minimo, pg_hba solo `hostssl` | `on` |
| 7 | agente_ia solo lectura | solo `GRANT SELECT` en tablas de negocio | `permission denied for table clientes` |
| 8 | Headers en Nginx | X-Frame-Options, HSTS, nosniff, CSP | headers en `curl -kI` |
| 9 | Certificado en Nginx | OpenSSL autofirmado (gen-certs.sh) | candado HTTPS |
| 10 | Volumenes 700 | setup.sh | `drwx------` en `data/*` |
| 11 | Logs de auditoria | `log_min_duration_statement=1000`, pg_stat_statements | consulta de 1.5 s visible |
| 12 | pg_settings_baseline | 06-baseline.sql | 8 parametros esperados vs actuales |

## Alertas de hardening de esta seccion

**H1 - Regla UFW modificada.** Alloy envia `auth.log` y `ufw.log` a Loki. Cada minuto N8N consulta Loki y alerta si aparece un `sudo ufw allow/deny/delete/...` o trafico permitido al puerto 5432.

```bash
sudo ufw allow 5432/tcp     # ataque A3: alerta en menos de 1 minuto
sudo ufw delete allow 5432/tcp
```

**H2 - pg_hba.conf o postgresql.conf modificado.** Postgres calcula el MD5 de sus propios archivos de configuracion (`fn_h2_hashes()`) y lo compara con el hash registrado al iniciar. N8N alerta una vez por cada cambio nuevo.

```bash
echo "# cambio no autorizado" >> postgres/conf/pg_hba.conf    # dispara H2
git checkout postgres/conf/pg_hba.conf                        # restaurar
# Si el cambio fue aprobado, registrar el nuevo hash:
docker exec -it nutri_postgres psql -U postgres -d nutrianimales_db -c "SELECT fn_h2_aprobar_cambio();"
```

Cada alerta queda registrada en `alertas_auditoria` y se envia a Telegram con el formato del enunciado. Los flujos corren cada minuto y ademas tienen un disparador "Probar manualmente" para la demo en vivo. `scripts/n8n-import.sh` se puede repetir: despublica, reimporta y vuelve a publicar.

`fn_h5_desviaciones()` ya compara la configuracion contra `pg_settings_baseline` y detecta reglas md5 en pg_hba; el flujo H5 puede usarla directamente.

## 6. Monitoreo de integridad de `sshd_config`

### Arquitectura

El host calcula SHA-256 de `/etc/ssh/sshd_config` cada cinco minutos. La línea
base local se protege como archivo root-owned `600`; el script no la envía. El
evento viaja por HTTPS al Webhook autenticado de n8n. n8n compara contra el
baseline en static data (inicializado con `SSHD_BASELINE_SHA256`), consulta GLPI
si hay cambio, actualiza/cierra el Incidente según la decisión y envía la alerta
Telegram. Cada quince minutos el flujo busca Incidentes críticos abiertos por
más de una hora y escala C3.

```mermaid
flowchart LR
  CFG["/etc/ssh/sshd_config"] --> HASH["hash_sshd.sh"]
  CRON["cron: cada 5 min"] --> HASH
  HASH -->|hostname, archivo, hash_actual, timestamp| WEB["Webhook n8n"]
  WEB --> CMP{"¿Hash igual al baseline?"}
  CMP -->|Sí| CLOSE["Cerrar Incidente previo si existe"]
  CMP -->|No| CHANGE{"¿Change aprobado vigente?"}
  CHANGE -->|Sí| C2["Actualizar baseline + Telegram C2"]
  CHANGE -->|No| TICKET["Crear Incidente crítico en GLPI"]
  TICKET --> C1["Telegram C1"]
  SCHED["Schedule n8n: cada 15 min"] --> QUERY["Buscar Incidentes críticos abiertos > 1 h"]
  QUERY --> C3["Telegram C3, sin duplicados"]
  GLPI["GLPI"] <--> CHANGE
  GLPI <--> TICKET
  GLPI <--> CLOSE
  GLPI --> QUERY
```

### Nodos y decisiones

- **Webhook de hash sshd_config** recibe POST autenticado. El script envía
  `hostname`, `archivo`, `hash_actual` y `timestamp` ISO-8601; nunca el hash base.
  La respuesta se emite al terminar el workflow: un hash coincidente termina con
  HTTP 200 y un fallo aguas abajo no se confirma como aceptación inmediata.
- **Validar evento y comparar hash** valida los campos y compara SHA-256 con el
  baseline persistido en static data de n8n, o con `SSHD_BASELINE_SHA256` al iniciar.
  Si coincide, no genera alerta y termina con HTTP 200. Si difiere, sigue a GLPI.
- **GLPI - Buscar Change aprobado** consulta por host, archivo y ventana vigente.
  Si encuentra un Change aprobado, actualiza el baseline, envía C2 y cierra un
  Incidente anterior si existe. Sin Change aprobado, crea un Incidente crítico y
  envía C1. Al restaurar el hash al baseline, cierra el Incidente registrado por
  este workflow.
- **Cada 15 minutos - escalamiento C3** consulta Incidentes críticos abiertos
  con antigüedad mayor a una hora. El estado estático `notifiedC3` evita volver a
  notificar el mismo ID.
- Las ramas `modo_prueba` y los disparadores manuales C1/C2 y C3 simulan GLPI;
  Telegram requiere sus Credentials de n8n, pero las pruebas no dependen de GLPI.

### Alertas

| Alerta | Condición | Mensaje |
|---|---|---|
| C1 | Cambio detectado sin Change aprobado | Crítica; ID/enlace del Incidente, host, archivo, hash corto y hora. |
| C2 | Cambio detectado con Change aprobado vigente | Informativa; ID/enlace del Change, host, archivo, hash corto y hora. |
| C3 | Incidente crítico abierto durante más de 1 hora | Escalamiento; ID/enlace del Incidente y contexto del archivo. |

Las plantillas y el procedimiento para generar las tres alertas y guardar las
capturas `C1.png`, `C2.png`, `C3.png` están en
[docs/telegram/README.md](docs/telegram/README.md). Las capturas son evidencia
pendiente de tomar en la instancia Telegram de demostración.

### Pruebas y limitaciones

Validaciones locales ejecutadas: `bash -n script/hash_sshd.sh`, ShellCheck,
`jq . n8n/workflows/sshd_integrity_glpi.json`, comprobación del grafo y sintaxis
JavaScript de nodos Code, simulación aislada de las ramas C1/C2/C3 (incluida la
deduplicación C3 y el aislamiento de modo prueba), round-trip del escape JSON del
script, `docker compose config -q` y `git diff --check`. No se ejecutó el script
en el host monitoreado ni se enviaron mensajes Telegram: esos pasos requieren
root, el Webhook y las Credentials reales. Los nodos GLPI requieren además una
instancia local y el contrato para la prueba de integración.

No se encontró en el repositorio un contrato GLPI ni un informe separado. Por eso
los endpoints, nombres de campos, entidades, estados, categorías, filtros, ventana
vigente y estructura de respuesta GLPI quedan marcados `<..._PENDIENTE>` en el
workflow y deben sustituirse según el contrato. Los verbos HTTP GET/POST/PATCH y el
tipo genérico de credencial HTTP son provisionales y deben verificarse frente a la
instancia/contrato. Las credenciales API deben añadirse en n8n Credentials; no se
incluyen tokens en archivos. Revisa
[docs/sshd-integrity/README.md](docs/sshd-integrity/README.md) para configurar
cron, secretos y baseline.

Supuesto documentado: el baseline de entorno inicializa un único host/archivo;
cada host adicional necesita un baseline propio. Los intervalos de 5 y 15 minutos
y las definiciones de C1/C2/C3 siguen los valores de fallback pedidos, al no haber
definiciones contractuales en el repositorio.

## Carga con pgbench y reporte con pgBadger

Solo necesitan el servicio `postgres` corriendo y `.env`. Ninguno instala nada en el host.

```bash
./scripts/carga_pgbench.sh           # esquema bench, 10 clientes, 60 s; termina con el top de pg_stat_statements
./scripts/carga_pgbench.sh --lenta   # ademas, una consulta de 1.5 s que queda en los logs para R1
./scripts/reporte_pgbadger.sh        # genera reportes/pgbadger.html a partir de docker logs
open reportes/pgbadger.html          # macOS; en Ubuntu: xdg-open
```

- Cada corrida de pgbench recrea las tablas de `bench`. No toca las tablas de negocio ni reinicia `pg_stat_statements`, asi que sus estadisticas son acumuladas.
- Con `log_min_duration_statement = 1000`, el reporte solo muestra como consultas lentas las de 1 s o mas: la carga normal de pgbench no aparece ahi.
- En las bases inicializadas a partir de este cambio, las contrasenas de `05-roles.sh` no quedan en `docker logs` ni en `pg_stat_statements`. El enmascarado de `reporte_pgbadger.sh` es una segunda capa para bases creadas antes: esas conservan las contrasenas hasta recrearlas, asi que no capture su `docker logs` sin filtrar.

## Usuarios de base de datos

| Usuario | Rol | Uso |
|---|---|---|
| postgres | superusuario | administracion |
| agente_ia | solo SELECT en tablas de negocio | bot de Telegram con Groq |
| ti_db | rol_ti + pg_monitor | credencial de los flujos de N8N |
| gerente_db | rol_gerente | reportes, sin auditoria |
| auditor_db | rol_auditor | auditoria y estadisticas |

Todas las contrasenas estan en `.env`. Ninguna esta escrita en el repositorio.

## Nota sobre Filebeat

El enunciado menciona Filebeat + Loki. Filebeat no tiene salida nativa a Loki (requeriria Logstash con un plugin) y Promtail, el agente original de Loki, llego a fin de vida el 2 de marzo de 2026. Se usa Grafana Alloy, su reemplazo oficial, con la misma funcion: leer `ufw.log` y `auth.log` y enviarlos a Loki.

## Estado de pruebas

Probado fuera de Docker (PostgreSQL 16 y n8n 2.44.6 nativos):

- Los 6 scripts de `postgres/init` sobre una base nueva.
- Puntos 5, 6, 7, 11 y 12, RBAC (gerente sin acceso a auditoria) y triggers con valor antes/despues.
- H2 y H5 detectan cambios; H2 alerta una sola vez por cambio.
- Flujos H1 y H2 importados, publicados y ejecutados de punta a punta (H1 contra un Loki simulado). Telegram no se pudo probar.

Pendiente de probar en la VM: `docker compose up` completo, Nginx (`docker exec nutri_nginx nginx -t`), pgAdmin detras de `/pgadmin/`, Loki + Alloy reales y el envio a Telegram.

## Reiniciar desde cero

Los scripts de `postgres/init` solo corren con el volumen vacio:

```bash
docker compose down
sudo rm -rf data/postgres && mkdir -m 700 data/postgres
docker compose up -d
```

## Secretos

`.env` nunca se sube al repositorio. Si un secreto se filtra, se revoca y rota aunque el commit se revierta (seccion 9).
