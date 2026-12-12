#!/usr/bin/env python3
"""Carga la configuracion base de GLPI para el Proyecto II (NutriAnimales S.A.).

Crea, si no existen (se puede correr varias veces):
  - Categoria ITIL "Seguridad > Configuracion critica"
  - Nivel de servicio "NutriAnimales ITSM" con SLA de resolucion (TTR):
      SLA Critico 1h, SLA Alta 4h, SLA Media 8h, SLA Baja 24h
  - Regla de negocio: tickets nuevos con esa categoria -> SLA Critico 1h
  - CMDB: servidor nutrianimales-srv01 + cada contenedor Docker como activo,
    vinculado al servidor como maquina virtual y en el analisis de impacto
  - Usuario n8n-bot con perfil Technician
  - Derecho "Cambiar la prioridad" para Technician (N8N crea incidentes con prioridad 6)

Uso (en el host, desde la carpeta del proyecto):
  python3 scripts/glpi_setup.py            # lee .env
  python3 scripts/glpi_setup.py --dry-run  # solo muestra lo que haria

Solo usa la libreria estandar de Python 3.
"""
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

CATEGORY_PARENT = "Seguridad"
CATEGORY_CHILD = "Configuración crítica"
SLM_NAME = "NutriAnimales ITSM"
SLAS = [  # (nombre, horas)  -> todos son TTR (tiempo de resolucion)
    ("SLA Crítico 1h", 1),
    ("SLA Alta 4h", 4),
    ("SLA Media 8h", 8),
    ("SLA Baja 24h", 24),
]
CRITICAL_SLA = "SLA Crítico 1h"
RULE_NAME = "Configuración crítica -> SLA Crítico 1h"
BOT_LOGIN = "n8n-bot"
TECHNICIAN_PROFILE_ID = 6  # perfil "Technician" de una instalacion limpia
TICKET_CHANGE_PRIORITY = 65536  # derecho "Cambiar la prioridad" (Ticket::CHANGEPRIORITY)
SERVER_TYPE = "Servidor"
CONTAINER_TYPE = "Contenedor Docker"
VM_TYPE = "Docker"

# Si "docker ps" no esta disponible se usa esta lista (stack Proyecto I + GLPI)
FALLBACK_CONTAINERS = [
    ("nutri_postgres", "postgres"),
    ("nutri_n8n", "n8nio/n8n"),
    ("nutri_nginx", "nginx"),
    ("nutri_pgadmin", "dpage/pgadmin4"),
    ("nutri_loki", "grafana/loki"),
    ("nutri_alloy", "grafana/alloy"),
    ("nutri_glpi", "glpi/glpi"),
    ("nutri_glpi_db", "mariadb"),
]

SLA_TYPE_TTR = 0
RULE_ON_ADD = 1
RULE_CONDITION_IS = 0


def load_env(path=".env"):
    env = dict(os.environ)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                env.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    return env


class Glpi:
    def __init__(self, url, app_token, login, password, dry_run=False):
        self.base = url.rstrip("/") + "/apirest.php"
        self.app_token = app_token
        self.dry_run = dry_run
        self.session = None
        self._fake_id = 9000
        if not dry_run:
            basic = base64.b64encode(f"{login}:{password}".encode()).decode()
            data = self._call("GET", "/initSession",
                              extra={"Authorization": f"Basic {basic}"})
            self.session = data["session_token"]

    def _call(self, method, path, body=None, extra=None):
        headers = {"Content-Type": "application/json"}
        if self.app_token:
            headers["App-Token"] = self.app_token
        if self.session:
            headers["Session-Token"] = self.session
        headers.update(extra or {})
        payload = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=payload,
                                     headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode() or "null"
                return json.loads(raw)
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")
            raise RuntimeError(f"{method} {path} -> HTTP {err.code}: {detail}") from None

    def find(self, itemtype, /, **fields):
        """Busca por coincidencia exacta de los campos dados."""
        if self.dry_run:
            return None
        query = {"range": "0-999"}
        for key, value in fields.items():
            if isinstance(value, str):
                query[f"searchText[{key}]"] = value
        data = self._call("GET", f"/{itemtype}?{urllib.parse.urlencode(query)}")
        for item in data or []:
            if all(str(item.get(k)) == str(v) for k, v in fields.items()):
                return item
        return None

    def create(self, itemtype, data):
        if self.dry_run:
            self._fake_id += 1
            shown = {k: "***" if k.startswith("password") else v for k, v in data.items()}
            print(f"   [dry-run] POST {itemtype} {json.dumps(shown, ensure_ascii=False)}")
            return self._fake_id
        result = self._call("POST", f"/{itemtype}", {"input": data})
        if isinstance(result, list):
            result = result[0]
        return int(result["id"])

    def ensure(self, itemtype, match, extra=None, label=None):
        found = self.find(itemtype, **match)
        name = label or match.get("name", "")
        if found:
            print(f"   = {itemtype} '{name}' ya existe (id {found['id']})")
            return int(found["id"])
        new_id = self.create(itemtype, {**match, **(extra or {})})
        print(f"   + {itemtype} '{name}' creado (id {new_id})")
        return new_id

    def close(self):
        if self.session:
            try:
                self._call("GET", "/killSession")
            except RuntimeError:
                pass


def docker_containers():
    try:
        out = subprocess.run(
            ["docker", "ps", "--format", "{{.Names}}|{{.Image}}"],
            capture_output=True, text=True, timeout=15, check=True).stdout
        rows = [tuple(line.split("|", 1)) for line in out.splitlines() if "|" in line]
        if rows:
            return sorted(rows)
    except (OSError, subprocess.SubprocessError):
        pass
    print("   ! no se pudo leer 'docker ps', se usa la lista por defecto")
    return FALLBACK_CONTAINERS


def setup_categories(g):
    print("1. Categoria ITIL")
    parent = g.ensure("ITILCategory", {"name": CATEGORY_PARENT},
                      {"is_incident": 1, "is_problem": 1, "is_change": 1,
                       "is_request": 0, "entities_id": 0, "is_recursive": 1})
    child = g.ensure("ITILCategory",
                     {"name": CATEGORY_CHILD, "itilcategories_id": parent},
                     {"is_incident": 1, "is_problem": 1, "is_change": 1,
                      "is_request": 0, "entities_id": 0, "is_recursive": 1,
                      "comment": "Cambios en archivos de configuracion critica "
                                 "(sshd_config). ISO 27001 A.8.9 / A.8.32."})
    return child


def setup_slas(g):
    print("2. Nivel de servicio y SLA")
    slm = g.ensure("SLM", {"name": SLM_NAME},
                   {"entities_id": 0, "is_recursive": 1, "calendars_id": 0,
                    "comment": "Niveles de servicio del Proyecto II. Calendario 24/7."})
    ids = {}
    for name, hours in SLAS:
        ids[name] = g.ensure("SLA", {"name": name, "slms_id": slm},
                             {"type": SLA_TYPE_TTR, "number_time": hours,
                              "definition_time": "hour", "calendars_id": 0,
                              "entities_id": 0, "is_recursive": 1})
    return ids


def setup_rule(g, category_id, sla_id):
    print("3. Regla de negocio (categoria -> SLA critico)")
    existing = g.find("RuleTicket", name=RULE_NAME)
    if existing:
        print(f"   = RuleTicket '{RULE_NAME}' ya existe (id {existing['id']})")
        return
    rule = g.create("RuleTicket", {
        "name": RULE_NAME, "sub_type": "RuleTicket", "match": "AND",
        "is_active": 1, "condition": RULE_ON_ADD, "entities_id": 0,
        "is_recursive": 1,
        "description": "Asigna el SLA critico de 1 hora a incidentes de "
                       "configuracion critica (ISO 27001 A.5.26)."})
    g.create("RuleCriteria", {"rules_id": rule, "criteria": "itilcategories_id",
                              "condition": RULE_CONDITION_IS,
                              "pattern": str(category_id)})
    g.create("RuleAction", {"rules_id": rule, "action_type": "assign",
                            "field": "slas_id_ttr", "value": str(sla_id)})
    print(f"   + RuleTicket '{RULE_NAME}' creada (id {rule})")


def link_vm(g, server_id, name, image, vm_type_id):
    """Registra el contenedor en la pestana 'Virtualizacion' del servidor.
    GLPI 11 usa ItemVirtualMachine; versiones anteriores ComputerVirtualMachine."""
    data = {"name": name, "virtualmachinetypes_id": vm_type_id,
            "comment": f"Imagen: {image}"}
    attempts = [
        ("ItemVirtualMachine", {"itemtype": "Computer", "items_id": server_id}),
        ("ComputerVirtualMachine", {"computers_id": server_id}),
    ]
    for itemtype, owner in attempts:
        try:
            if g.find(itemtype, name=name, **owner):
                print(f"     = VM '{name}' ya vinculada")
                return
            g.create(itemtype, {**data, **owner})
            print(f"     + VM '{name}' vinculada ({itemtype})")
            return
        except RuntimeError as err:
            last = err
    print(f"     ! no se pudo vincular VM '{name}': {last}")


def link_impact(g, server_id, container_id, name):
    """Relacion servidor -> contenedor en el analisis de impacto."""
    try:
        match = {"itemtype_source": "Computer", "items_id_source": server_id,
                 "itemtype_impacted": "Computer", "items_id_impacted": container_id}
        if not g.dry_run:
            rows = g._call("GET", "/ImpactRelation?range=0-999") or []
            if any(all(str(r.get(k)) == str(v) for k, v in match.items()) for r in rows):
                print(f"     = impacto servidor -> '{name}' ya existe")
                return
        g.create("ImpactRelation", match)
        print(f"     + impacto servidor -> '{name}'")
    except RuntimeError as err:
        print(f"     ! no se pudo crear la relacion de impacto para '{name}': {err}")


def setup_cmdb(g, host_name):
    print("4. CMDB")
    server_type = g.ensure("ComputerType", {"name": SERVER_TYPE})
    container_type = g.ensure("ComputerType", {"name": CONTAINER_TYPE})
    vm_type = g.ensure("VirtualMachineType", {"name": VM_TYPE})
    server = g.ensure("Computer", {"name": host_name},
                      {"computertypes_id": server_type, "entities_id": 0,
                       "comment": "Servidor del stack NutriAnimales (Proyecto I + II). "
                                  "Archivo critico vigilado: /etc/ssh/sshd_config."})
    for name, image in docker_containers():
        cid = g.ensure("Computer", {"name": name},
                       {"computertypes_id": container_type, "entities_id": 0,
                        "comment": f"Contenedor Docker en {host_name}. Imagen: {image}"})
        link_vm(g, server, name, image, vm_type)
        link_impact(g, server, cid, name)
    return server


def setup_bot_user(g, password):
    print("5. Usuario de API n8n-bot")
    user = g.find("User", name=BOT_LOGIN)
    if user:
        print(f"   = User '{BOT_LOGIN}' ya existe (id {user['id']})")
        return
    if not password:
        print("   ! falta N8N_BOT_PASSWORD en .env; se omite")
        return
    # profiles_id = perfil predeterminado. Sin esto GLPI abre la sesion de la API
    # con Self-Service (asignado por la regla por defecto) y da 403 en Change/Problem.
    uid = g.create("User", {"name": BOT_LOGIN, "realname": "Automatizacion N8N",
                            "password": password, "password2": password,
                            "is_active": 1, "profiles_id": TECHNICIAN_PROFILE_ID})
    g.create("Profile_User", {"users_id": uid, "profiles_id": TECHNICIAN_PROFILE_ID,
                              "entities_id": 0, "is_recursive": 1})
    print(f"   + User '{BOT_LOGIN}' creado (id {uid}) con perfil Technician")


def setup_bot_rights(g):
    """Sin este derecho GLPI ignora la prioridad 6 que envia N8N y la recalcula con la
    matriz urgencia x impacto (5 x 5 = 5). C3 solo vigila incidentes de prioridad 6."""
    print("6. Derecho 'Cambiar la prioridad' en el perfil Technician")
    if g.dry_run:
        print("   [dry-run] PUT ProfileRight ticket |= 65536")
        return
    rows = g._call("GET", f"/Profile/{TECHNICIAN_PROFILE_ID}/ProfileRight?range=0-999") or []
    right = next((r for r in rows if r["name"] == "ticket"), None)
    if not right:
        print("   ! no se encontro el derecho 'ticket' del perfil Technician")
        return
    current = int(right["rights"])
    if current & TICKET_CHANGE_PRIORITY:
        print("   = ya lo tiene")
        return
    g._call("PUT", f"/ProfileRight/{right['id']}",
            {"input": {"id": right["id"], "rights": current | TICKET_CHANGE_PRIORITY}})
    print("   + agregado")


def main():
    dry_run = "--dry-run" in sys.argv
    env = load_env()
    missing = [k for k in ("GLPI_URL", "GLPI_ADMIN_USER", "GLPI_ADMIN_PASSWORD")
               if not env.get(k)]
    if missing and not dry_run:
        sys.exit(f"Faltan variables en .env: {', '.join(missing)}")
    g = Glpi(env.get("GLPI_URL", "http://localhost:8090"), env.get("GLPI_APP_TOKEN", ""),
             env.get("GLPI_ADMIN_USER", ""), env.get("GLPI_ADMIN_PASSWORD", ""),
             dry_run=dry_run)
    try:
        category = setup_categories(g)
        slas = setup_slas(g)
        setup_rule(g, category, slas[CRITICAL_SLA])
        setup_cmdb(g, env.get("HOST_NAME", "nutrianimales-srv01"))
        setup_bot_user(g, env.get("N8N_BOT_PASSWORD", ""))
        setup_bot_rights(g)
    finally:
        g.close()
    print("\nListo. IDs para el contrato del grupo:")
    print(f"  categoria '{CATEGORY_PARENT} > {CATEGORY_CHILD}': {category}")
    for name, sid in slas.items():
        print(f"  {name}: {sid}")


if __name__ == "__main__":
    main()
