# Alertas Telegram C1, C2 y C3

## Preparación

1. Importa `n8n/workflows/sshd_integrity_glpi.json` desde n8n.
2. En **Credentials**, asigna la credencial existente `Telegram NutriAnimales`
   (o crea una credencial Telegram API con el bot token) y el `chat_id` configurado
   en `TELEGRAM_CHAT_ID`. No guardes el bot token en el workflow.
3. Configura la credencial de autenticación del Webhook con encabezado
   `Authorization` y valor `Bearer <token>`. Copia el mismo token a
   `/etc/hash_sshd.env` en el host del script.
4. Completa el baseline n8n y activa el workflow para probar el Webhook. Las ramas
   de GLPI requieren los placeholders del contrato y no se usan en las pruebas de
   esta guía.
5. Para los disparadores/mock C1, C2 y C3, configura
   `HASH_SSHD_ENVIRONMENT=test` en el `.env` de una instancia aislada, recrea n8n
   para cargarlo y ejecuta las pruebas ahí. Restablece `production` después. En
   producción el valor por defecto es `production`; los datos de prueba no deben
   habilitarse allí.

## Plantillas

Las plantillas incorporan host, archivo, los primeros 12 caracteres del SHA-256,
hora, ID y enlace cuando esté disponible.

**C1 — cambio no autorizado, crítico**

```text
🔴 C1 - Cambio detectado SIN Change aprobado (crítico)
Host: <hostname>
Archivo: <archivo>
Hash: <12 caracteres>
Hora: <timestamp>
Incidente: <ID de Incidente>
Enlace GLPI: <URL o placeholder pendiente>
```

**C2 — cambio autorizado, informativo**

```text
🟡 C2 - Cambio autorizado
Host: <hostname>
Archivo: <archivo>
Hash: <12 caracteres>
Hora: <timestamp>
Change: <ID del Change>
Enlace GLPI: <URL o placeholder pendiente>
```

**C3 — escalamiento de Incidente crítico abierto por más de una hora**

```text
🚨 C3 - Escalamiento: Incidente crítico abierto por más de 1 hora
Host: <hostname>
Archivo: <archivo>
Hash: <12 caracteres>
Hora: <timestamp>
Incidente: <ID de Incidente>
Enlace GLPI: <URL o placeholder pendiente>
```

## Generar las alertas de prueba y guardar capturas

Estas pruebas no invocan GLPI. Mantén la rama seleccionada en modo de prueba y
verifica que la ejecución llega al nodo Telegram correspondiente.

### C1.png

1. Abre el workflow y ejecuta **Probar alerta C1 o C2 sin GLPI**.
2. En **Evento de prueba C1/C2**, deja `mock_change_aprobado` en `false`.
3. Ejecuta el flujo. La simulación produce el ID `DEMO-TICKET-C1` y debe llegar
   a **Telegram - C1 cambio no autorizado**.
4. Confirma la alerta en el chat y captura el mensaje como `C1.png`.

### C2.png

1. En **Evento de prueba C1/C2**, cambia `mock_change_aprobado` a `true`.
2. Ejecuta **Probar alerta C1 o C2 sin GLPI**. La simulación usa
   `DEMO-CHANGE-C2`, actualiza el baseline de prueba y evita los nodos GLPI.
3. Captura el mensaje como `C2.png`.

### C3.png

1. Ejecuta **Probar alerta C3 sin GLPI**. El nodo **Incidente crítico de prueba
   C3** crea un incidente ficticio con más de una hora de antigüedad.
2. La ejecución debe llegar a **Telegram - C3 escalamiento**. Captura el mensaje
   como `C3.png`.
3. Guarda las tres imágenes en `docs/telegram/` con los nombres exactos
   `C1.png`, `C2.png` y `C3.png`.

Las capturas no se incluyen en el repositorio: deben tomarse en el entorno de
demostración después de configurar Telegram. El registro C3 se conserva en static
data para evitar duplicados; para repetir una captura de C3, limpia el ID de prueba
`DEMO-TICKET-C3` de `notifiedC3` en el estado del workflow o usa otro ID.

## Pruebas de GLPI local

Los nodos GLPI quedan importables, pero el repositorio no contiene el contrato
GLPI. Antes de probarlos, reemplaza `<..._PENDIENTE>` con endpoints, campos,
categorías, estados, filtros y estructura de respuesta definidos por el contrato;
configura su credencial en n8n y completa `GLPI_API_BASE_URL` y, si aplica, las
plantillas de URL de interfaz. Verifica primero la búsqueda de Change aprobado,
creación/cierre del Incidente y consulta de C3 desde las ejecuciones manuales.
