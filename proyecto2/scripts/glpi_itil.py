#!/usr/bin/env python3
"""Procesos ITIL en GLPI para el Proyecto II (Persona 3): cambios, problemas
y no conformidades de la auditoria interna.

Subcomandos (correr en el host, desde proyecto2/, con el .env de glpi_setup.py):

  python3 scripts/glpi_itil.py preparar
      Una sola vez, despues de glpi_setup.py. Crea:
        - usuario aprobador "gerente.ti" (perfil Supervisor)
        - plantilla de Change con plan de despliegue, plan de reversion y
          checklist predefinidos (reversion obligatoria) y plantilla de Problem
          con sintoma, impacto y causa raiz; ambas asociadas a la categoria
          "Seguridad > Configuracion critica"
        - categoria "Auditoria interna > No conformidad"

  python3 scripts/glpi_itil.py problema --ticket N [--change M]
      Paso 5 del estudio de caso: Problem con causa raiz vinculado al
      incidente N (y al Change M), y el servidor de la CMDB vinculado a ambos.

  python3 scripts/glpi_itil.py no-conformidades --ticket N [--change M]
      Requerimiento 6: registra las 2 no conformidades con su accion correctiva.

  python3 scripts/glpi_itil.py change --ticket N
      RESPALDO del paso 7 (en la exposicion el Change se crea desde la
      interfaz): crea el Change vinculado al incidente, pide la aprobacion a
      gerente.ti y la aprueba con su sesion.

  python3 scripts/glpi_itil.py ejecutar-change --change M
      RESPALDO: marca el Change como aplicado (ejecutado) despues de revertir.

Solo usa la libreria estandar de Python 3.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from glpi_setup import CATEGORY_CHILD, Glpi, load_env  # noqa: E402

HOST = "nutrianimales-srv01"
APPROVER_LOGIN = "gerente.ti"
APPROVER_PROFILE_ID = 7          # perfil "Supervisor" de una instalacion limpia
CHANGE_TEMPLATE = "Cambio de configuración crítica"
PROBLEM_TEMPLATE = "Problema de configuración crítica"
NC_PARENT, NC_CHILD = "Auditoría interna", "No conformidad"

# Estados ITIL de GLPI (CommonITILObject / CommonITILValidation)
ST_ASSIGNED, ST_SOLVED = 2, 5
VALIDATION_WAITING, VALIDATION_ACCEPTED = 2, 3

CHANGE_NAME = "Revertir cambio no autorizado en sshd_config"
CHANGE_CONTENT = (
    "<p>Revertir la línea <code>PermitRootLogin yes</code> agregada sin autorización en "
    "/etc/ssh/sshd_config de nutrianimales-srv01 y devolver el archivo a su línea base.</p>")
ROLLOUT = (
    "<ol><li>Respaldar /etc/ssh/sshd_config actual.</li>"
    "<li>Restaurar la versión de línea base (PermitRootLogin no).</li>"
    "<li>Validar la sintaxis con <code>sshd -t</code> y recargar el servicio ssh.</li>"
    "<li>Ejecutar hash_sshd.sh y confirmar que el hash vuelve a la línea base "
    "(N8N cierra el incidente).</li></ol>")
BACKOUT = (
    "<p>Si sshd no inicia o se pierde el acceso remoto: restaurar el respaldo tomado en el "
    "paso 1, validar con <code>sshd -t</code>, recargar ssh y verificar acceso por consola. "
    "Responsable: Gerencia de TI.</p>")
CHECKLIST = (
    "<ul><li>Change aprobado por gerente.ti antes de tocar el archivo</li>"
    "<li>sshd -t sin errores</li><li>Acceso SSH con usuario no root verificado</li>"
    "<li>Incidente cerrado por N8N</li></ul>")
CHANGE_IMPACT = (
    "<p>Bajo: recarga del servicio SSH de nutrianimales-srv01, sin afectar los contenedores "
    "del stack.</p>")

PROBLEM_NAME = "Cambio no autorizado en sshd_config (PermitRootLogin yes)"
PROBLEM_CONTENT = (
    "<p>Análisis del incidente de configuración crítica: se modificó /etc/ssh/sshd_config en "
    "nutrianimales-srv01 sin un Change aprobado. N8N lo detectó por el cambio del hash "
    "SHA-256 (alertas C1 y C2).</p>")
SYMPTOM = (
    "<p>El hash SHA-256 de sshd_config difiere de la línea base; se habilitó "
    "<code>PermitRootLogin yes</code>.</p>")
IMPACT = (
    "<p>Permite el inicio de sesión remoto como root: aumenta el riesgo de acceso no "
    "autorizado al servidor que aloja la base de datos con datos personales de clientes "
    "(Ley 8968). Incumple la política de control de cambios (ISO 27001 A.8.32).</p>")
CAUSE = (
    "<p><b>Causa raíz:</b> varios usuarios con privilegios de administrador (sudo) pueden "
    "editar archivos de configuración crítica sin pasar por el proceso de cambios; no hay un "
    "control técnico que impida el cambio, solo la detección posterior.</p>"
    "<p><b>Acciones:</b> restringir la edición de /etc/ssh a la Gerencia de TI, exigir Change "
    "aprobado en GLPI antes de cualquier cambio y mantener la vigilancia del hash cada 5 "
    "minutos.</p>")

NON_CONFORMITIES = [
    {
        "name": "NC-01: Cambio en configuración crítica sin Change aprobado",
        "content": (
            "<p><b>Hallazgo:</b> el {fecha_ref} se modificó /etc/ssh/sshd_config "
            "(PermitRootLogin yes) sin un Change aprobado en GLPI, como evidencian el "
            "incidente #{ticket} y las alertas C1 y C2.</p>"
            "<p><b>Requisito incumplido:</b> Política de control de cambios (docs/02) e "
            "ISO/IEC 27001 A.8.32 Gestión de cambios.</p>"
            "<p><b>Evidencia:</b> incidente #{ticket}, historial del ticket y alertas de "
            "Telegram.</p>"),
        "action": (
            "<p><b>Acción correctiva:</b> limitar por sudoers la edición de /etc/ssh a la "
            "Gerencia de TI, comunicar la política de cambios al personal técnico y revisar "
            "mensualmente los Changes contra las alertas C1. Responsable: Gerencia de TI. "
            "Plazo: 30 días.</p>"),
    },
    {
        "name": "NC-02: La política no define el procedimiento de cambio de emergencia",
        "content": (
            "<p><b>Hallazgo:</b> la reversión del incidente #{ticket} se tramitó como un "
            "Change normal{change_ref}; la política de cambios no define cómo aprobar y "
            "registrar un cambio de emergencia cuando hay un incidente crítico con SLA de "
            "1 hora en curso.</p>"
            "<p><b>Requisito incumplido:</b> ISO/IEC 27001 A.8.32 (procedimiento de cambios) "
            "y A.5.26 (respuesta a incidentes dentro del SLA).</p>"
            "<p><b>Evidencia:</b> Change{change_ref} y tiempos del incidente #{ticket} en "
            "GLPI.</p>"),
        "action": (
            "<p><b>Acción correctiva:</b> agregar a la política de cambios un procedimiento de "
            "cambio de emergencia (aprobación por la Gerencia de TI, registro posterior en "
            "GLPI dentro de 24 horas y revisión post-implementación). Responsable: "
            "responsable del SGSI. Plazo: 15 días.</p>"),
    },
]


def env_glpi(env, login=None, password=None):
    missing = [k for k in ("GLPI_URL", "GLPI_ADMIN_USER", "GLPI_ADMIN_PASSWORD") if not env.get(k)]
    if missing:
        sys.exit(f"Faltan variables en .env: {', '.join(missing)}")
    return Glpi(env["GLPI_URL"], env.get("GLPI_APP_TOKEN", ""),
                login or env["GLPI_ADMIN_USER"], password or env["GLPI_ADMIN_PASSWORD"])


def get(g, itemtype, item_id):
    return g._call("GET", f"/{itemtype}/{item_id}")


def update(g, itemtype, item_id, data):
    return g._call("PUT", f"/{itemtype}/{item_id}", {"input": {"id": item_id, **data}})


def category_id(g, name, parent=None):
    match = {"name": name}
    if parent is not None:
        match["itilcategories_id"] = parent
    found = g.find("ITILCategory", **match)
    return int(found["id"]) if found else None


def server_id(g):
    found = g.find("Computer", name=HOST)
    return int(found["id"]) if found else None


def link(g, itemtype, data, label):
    # GLPI 11 responde ERROR_GLPI_ADD sin detalle si el vínculo ya existe: se busca antes.
    try:
        if g.find(itemtype, **{k: v for k, v in data.items() if k != "link"}):
            print(f"   = vínculo {label} ya existe")
            return
        g.create(itemtype, data)
        print(f"   + vínculo {label}")
    except RuntimeError as err:
        if "Duplicate" in str(err) or "duplicate" in str(err) or "existe" in str(err):
            print(f"   = vínculo {label} ya existe")
        else:
            print(f"   ! no se pudo crear el vínculo {label}: {err}")


def search_option_ids(g, itemtype, table):
    """Mapa campo de BD -> id de opcion de busqueda (lo que usan las plantillas)."""
    opts = g._call("GET", f"/listSearchOptions/{itemtype}")
    return {o["field"]: int(k) for k, o in opts.items()
            if isinstance(o, dict) and k.isdigit() and o.get("table") == table}


def ensure_template(g, kind, name, predefined, mandatory):
    """kind: 'Change' o 'Problem'. predefined: {campo: valor}; mandatory: [campos]."""
    tpl_type = f"{kind}Template"
    fk = f"{kind.lower()}templates_id"
    tpl = g.ensure(tpl_type, {"name": name}, {"entities_id": 0, "is_recursive": 1,
                                              "comment": "Proyecto II - Persona 3"})
    ids = search_option_ids(g, kind, f"glpi_{kind.lower()}s")
    existing_pre = {str(r.get("num")) for r in
                    (g._call("GET", f"/{tpl_type}/{tpl}/{tpl_type}PredefinedField") or [])}
    existing_man = {str(r.get("num")) for r in
                    (g._call("GET", f"/{tpl_type}/{tpl}/{tpl_type}MandatoryField") or [])}
    for field, value in predefined.items():
        num = ids.get(field)
        if num is None:
            print(f"   ! campo '{field}' no encontrado en las opciones de {kind}")
        elif str(num) in existing_pre:
            print(f"   = predefinido {field} ya existe")
        else:
            g.create(f"{tpl_type}PredefinedField", {fk: tpl, "num": num, "value": value})
            print(f"   + predefinido {field}")
    for field in mandatory:
        num = ids.get(field)
        if num is None:
            print(f"   ! campo '{field}' no encontrado en las opciones de {kind}")
        elif str(num) in existing_man:
            print(f"   = obligatorio {field} ya existe")
        else:
            g.create(f"{tpl_type}MandatoryField", {fk: tpl, "num": num})
            print(f"   + obligatorio {field}")
    return tpl


def ensure_user(g, login, realname, password, profile_id):
    user = g.find("User", name=login)
    if user:
        print(f"   = User '{login}' ya existe (id {user['id']})")
        return int(user["id"])
    if not password:
        sys.exit("Falta GLPI_APROBADOR_PASSWORD en .env")
    uid = g.create("User", {"name": login, "realname": realname, "password": password,
                            "password2": password, "is_active": 1, "profiles_id": profile_id})
    g.create("Profile_User", {"users_id": uid, "profiles_id": profile_id,
                              "entities_id": 0, "is_recursive": 1})
    print(f"   + User '{login}' creado (id {uid})")
    return uid


# ---------------------------------------------------------------- subcomandos

def cmd_preparar(env, args):
    g = env_glpi(env)
    try:
        print("1. Usuario aprobador")
        ensure_user(g, APPROVER_LOGIN, "Gerencia de TI (aprobador de cambios)",
                    env.get("GLPI_APROBADOR_PASSWORD", ""), APPROVER_PROFILE_ID)

        print("2. Plantilla de Change")
        cat = category_id(g, CATEGORY_CHILD)
        if not cat:
            sys.exit(f"No existe la categoría '{CATEGORY_CHILD}': correr antes glpi_setup.py")
        ctpl = ensure_template(g, "Change", CHANGE_TEMPLATE, {
            "name": CHANGE_NAME, "content": CHANGE_CONTENT, "impactcontent": CHANGE_IMPACT,
            "rolloutplancontent": ROLLOUT, "backoutplancontent": BACKOUT,
            "checklistcontent": CHECKLIST,
        }, ["name", "backoutplancontent", "rolloutplancontent"])

        print("3. Plantilla de Problem")
        ptpl = ensure_template(g, "Problem", PROBLEM_TEMPLATE, {
            "name": PROBLEM_NAME, "content": PROBLEM_CONTENT, "symptomcontent": SYMPTOM,
            "impactcontent": IMPACT, "causecontent": CAUSE,
        }, ["name", "causecontent"])

        print("4. Plantillas asociadas a la categoría")
        update(g, "ITILCategory", cat, {"changetemplates_id": ctpl, "problemtemplates_id": ptpl})
        print(f"   + '{CATEGORY_CHILD}' usa '{CHANGE_TEMPLATE}' y '{PROBLEM_TEMPLATE}'")

        print("5. Categoría de no conformidades")
        parent = g.ensure("ITILCategory", {"name": NC_PARENT},
                          {"is_incident": 0, "is_request": 1, "is_problem": 0, "is_change": 0,
                           "entities_id": 0, "is_recursive": 1})
        g.ensure("ITILCategory", {"name": NC_CHILD, "itilcategories_id": parent},
                 {"is_incident": 0, "is_request": 1, "is_problem": 0, "is_change": 0,
                  "entities_id": 0, "is_recursive": 1,
                  "comment": "Hallazgos de la auditoría interna (requerimiento 6)."})
    finally:
        g.close()
    print("\nListo. Para el paso 7 en vivo: ver proyecto2/README.md sección 8.")


def cmd_problema(env, args):
    g = env_glpi(env)
    try:
        ticket = get(g, "Ticket", args.ticket)
        cat = category_id(g, CATEGORY_CHILD)
        print(f"Incidente #{args.ticket}: {ticket.get('name')}")
        existing = [p for p in (g._call("GET", f"/Ticket/{args.ticket}/Problem_Ticket") or [])]
        if existing:
            pid = int(existing[0]["problems_id"])
            print(f"   = el incidente ya tiene el Problem #{pid}")
        else:
            pid = g.create("Problem", {
                "name": PROBLEM_NAME, "content": PROBLEM_CONTENT, "entities_id": 0,
                "itilcategories_id": cat or 0, "urgency": 5, "impact": 5, "priority": 5,
                "status": ST_ASSIGNED, "symptomcontent": SYMPTOM, "impactcontent": IMPACT,
                "causecontent": CAUSE})
            print(f"   + Problem #{pid} creado con causa raíz")
            link(g, "Problem_Ticket", {"problems_id": pid, "tickets_id": args.ticket},
                 f"Problem #{pid} <-> incidente #{args.ticket}")
        if args.change:
            link(g, "Change_Problem", {"changes_id": args.change, "problems_id": pid},
                 f"Change #{args.change} <-> Problem #{pid}")
        srv = server_id(g)
        if srv:
            link(g, "Item_Problem", {"problems_id": pid, "itemtype": "Computer", "items_id": srv},
                 f"Problem #{pid} <-> {HOST} (CMDB)")
            # Normalmente ya lo vinculó N8N al crear el incidente. GLPI no deja agregar
            # elementos a un caso cerrado, así que aquí solo aplica si sigue abierto.
            link(g, "Item_Ticket", {"tickets_id": args.ticket, "itemtype": "Computer",
                                    "items_id": srv}, f"incidente #{args.ticket} <-> {HOST} (CMDB)")
    finally:
        g.close()


def cmd_no_conformidades(env, args):
    g = env_glpi(env)
    try:
        ticket = get(g, "Ticket", args.ticket)
        fecha_ref = str(ticket.get("date", ""))[:16]
        change_ref = f" #{args.change}" if args.change else ""
        nc_parent = category_id(g, NC_PARENT)
        nc_cat = category_id(g, NC_CHILD, nc_parent) if nc_parent else None
        if not nc_cat:
            sys.exit("Falta la categoría de no conformidades: correr antes 'preparar'")
        approver = g.find("User", name=APPROVER_LOGIN)
        for nc in NON_CONFORMITIES:
            found = g.find("Ticket", name=nc["name"])
            if found:
                print(f"   = '{nc['name']}' ya existe (#{found['id']})")
                continue
            fmt = {"ticket": args.ticket, "change_ref": change_ref, "fecha_ref": fecha_ref}
            tid = g.create("Ticket", {
                "name": nc["name"], "content": nc["content"].format(**fmt), "type": 2,
                "itilcategories_id": nc_cat, "urgency": 3, "impact": 3, "priority": 3,
                "entities_id": 0})
            task = {"tickets_id": tid, "content": nc["action"], "state": 1}
            if approver:
                task["users_id_tech"] = int(approver["id"])
            g.create("TicketTask", task)
            link(g, "Ticket_Ticket", {"tickets_id_1": tid, "tickets_id_2": args.ticket, "link": 1},
                 f"#{tid} <-> incidente #{args.ticket}")
            if args.change:
                link(g, "Change_Ticket", {"changes_id": args.change, "tickets_id": tid},
                     f"#{tid} <-> Change #{args.change}")
            print(f"   + #{tid} {nc['name']} (acción correctiva como tarea)")
    finally:
        g.close()


def cmd_change(env, args):
    g = env_glpi(env)
    try:
        approver = g.find("User", name=APPROVER_LOGIN)
        if not approver:
            sys.exit("Falta el usuario gerente.ti: correr antes 'preparar'")
        cat = category_id(g, CATEGORY_CHILD)
        cid = g.create("Change", {
            "name": CHANGE_NAME, "content": CHANGE_CONTENT, "entities_id": 0,
            "itilcategories_id": cat or 0, "urgency": 4, "impact": 3, "priority": 4,
            "impactcontent": CHANGE_IMPACT, "rolloutplancontent": ROLLOUT,
            "backoutplancontent": BACKOUT, "checklistcontent": CHECKLIST})
        print(f"   + Change #{cid} creado")
        link(g, "Change_Ticket", {"changes_id": cid, "tickets_id": args.ticket},
             f"Change #{cid} <-> incidente #{args.ticket}")
        uid = int(approver["id"])
        vid = g.create("ChangeValidation", {
            "changes_id": cid, "users_id_validate": uid,          # GLPI 10
            "itemtype_target": "User", "items_id_target": uid,     # GLPI 11
            "comment_submission": "Aprobar la reversión de sshd_config (incidente "
                                  f"#{args.ticket})."})
        print(f"   + aprobación #{vid} solicitada a {APPROVER_LOGIN}")
    finally:
        g.close()
    ga = env_glpi(env, APPROVER_LOGIN, env.get("GLPI_APROBADOR_PASSWORD", ""))
    try:
        update(ga, "ChangeValidation", vid, {
            "changes_id": cid, "status": VALIDATION_ACCEPTED,
            "comment_validation": "Aprobado: reversión a la línea base con plan de reversión."})
        print(f"   + aprobado por {APPROVER_LOGIN}")
    finally:
        ga.close()
    print(f"\nChange #{cid} aprobado. Revertir sshd_config, correr hash_sshd.sh y luego:")
    print(f"  python3 scripts/glpi_itil.py ejecutar-change --change {cid}")


def cmd_ejecutar_change(env, args):
    g = env_glpi(env)
    try:
        change = get(g, "Change", args.change)
        if int(change.get("global_validation") or 0) != VALIDATION_ACCEPTED:
            sys.exit(f"El Change #{args.change} no está aprobado (global_validation="
                     f"{change.get('global_validation')}).")
        g.create("ChangeTask", {"changes_id": args.change, "state": 2,
                                "content": "<p>sshd_config restaurado a la línea base, sshd -t "
                                           "sin errores y hash verificado por N8N.</p>"})
        g.create("ITILSolution", {"itemtype": "Change", "items_id": args.change,
                                  "content": "<p>Cambio ejecutado: configuración revertida a la "
                                             "línea base.</p>"})
        update(g, "Change", args.change, {"status": ST_SOLVED})
        print(f"   + Change #{args.change} en estado Aplicado (ejecutado)")
    finally:
        g.close()


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("preparar")
    for name in ("problema", "no-conformidades"):
        s = sub.add_parser(name)
        s.add_argument("--ticket", type=int, required=True)
        s.add_argument("--change", type=int)
    s = sub.add_parser("change")
    s.add_argument("--ticket", type=int, required=True)
    s = sub.add_parser("ejecutar-change")
    s.add_argument("--change", type=int, required=True)
    args = p.parse_args()
    env = load_env()
    {"preparar": cmd_preparar, "problema": cmd_problema,
     "no-conformidades": cmd_no_conformidades, "change": cmd_change,
     "ejecutar-change": cmd_ejecutar_change}[args.cmd](env, args)


if __name__ == "__main__":
    main()
