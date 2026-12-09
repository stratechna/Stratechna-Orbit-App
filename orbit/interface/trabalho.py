"""Tarefas e projetos dentro da interface /orbit (A2 do plano da interface única, 20-11-2026).

Uma só lista de tarefas para a pessoa: as do CRM (`CRM Task`, ligadas a negócios/leads/contactos) e as dos projetos
(`Task` do ERPNext Projects, atribuídas pelo `_assign`). Os projetos são os do ERPNext (`Project`). Tudo pela API
do Frappe com as permissões da pessoa; nada das apps é alterado.
"""
from __future__ import annotations

import json

import frappe
from frappe.utils import add_days, cint, flt, getdate, nowdate

FEITAS_CRM = ("Done", "Canceled")
FEITAS_PROJ = ("Completed", "Cancelled", "Template")
ESTADOS_PROJ = [("Open", "Por fazer"), ("Working", "Em curso"), ("Pending Review", "Para rever"),
                ("Overdue", "Atrasada"), ("Completed", "Concluída")]
PRIOR = {"Low": "Baixa", "Medium": "Média", "High": "Alta", "Urgent": "Urgente"}


def _guarda():
    from orbit.interface.api import _guarda as g
    g()


def _nome(u):
    from orbit.interface.api import _nome_user
    return _nome_user(u)


def _dono(assign):
    try:
        lst = json.loads(assign or "[]")
    except Exception:  # noqa: BLE001
        lst = []
    return lst[0] if lst else None


@frappe.whitelist()
def tarefas(vista: str = "minhas", projeto: str = "", q: str = ""):
    _guarda()
    u = frappe.session.user
    out = []
    q = (q or "").strip()
    if not projeto:
        f = {"status": ["not in", FEITAS_CRM]}
        if vista == "minhas":
            f["assigned_to"] = u
        for t in frappe.get_list("CRM Task", filters=f, fields=["name", "title", "status", "priority", "due_date", "assigned_to",
                                 "reference_doctype", "reference_docname", "creation"], or_filters=[["title", "like", f"%{q}%"]] if q else None,
                                 order_by="due_date asc", limit=300):
            from orbit.interface.api import _titulo
            out.append({"tipo": "crm", "id": t.name, "titulo": t.title, "estado": t.status, "prioridade": PRIOR.get(t.priority, t.priority),
                        "data": str(getdate(t.due_date)) if t.due_date else None, "dono": _nome(t.assigned_to),
                        "ref": [t.reference_doctype, t.reference_docname] if t.reference_docname else None,
                        "ref_titulo": _titulo(t.reference_doctype, t.reference_docname) if t.reference_docname else "",
                        "criada": str(t.creation)})
    f = {"status": ["not in", FEITAS_PROJ], "is_group": 0}
    if projeto:
        f["project"] = projeto
    elif vista == "minhas":
        f["_assign"] = ["like", f'%"{u}"%']
    for t in frappe.get_list("Task", filters=f, fields=["name", "subject", "status", "priority", "exp_end_date", "project", "_assign", "creation"],
                             or_filters=[["subject", "like", f"%{q}%"]] if q else None, order_by="exp_end_date asc", limit=500):
        out.append({"tipo": "projeto", "id": t.name, "titulo": t.subject, "estado": t.status, "prioridade": PRIOR.get(t.priority, t.priority),
                    "data": str(getdate(t.exp_end_date)) if t.exp_end_date else None, "dono": _nome(_dono(t._assign)),
                    "projeto": t.project, "projeto_nome": frappe.db.get_value("Project", t.project, "project_name") if t.project else "", "criada": str(t.creation)})
    # 06-12-2026: também as tarefas criadas no calendário do Orbit Mail (VTODO) — só as da própria pessoa, nas duas
    # vistas (são da agenda dela; ninguém vê as dos outros).
    if not projeto:
        out += _do_calendario(u, q)
    hoje = getdate(nowdate())
    fim_semana = add_days(hoje, 6 - hoje.weekday())
    for t in out:
        d = getdate(t["data"]) if t["data"] else None
        t["grupo"] = ("sem_data" if not d else "atrasadas" if d < hoje else "hoje" if d == hoje
                      else "semana" if d <= getdate(fim_semana) else "depois")
    return out


# ── Tarefas do calendário do Orbit Mail (VTODO), 06-12-2026 ─────────────────────────────────────────────────
# Lêem-se pela base só de leitura do SOGo (`orbit.agenda.tarefas`); o id é «<pasta>/<ficheiro .ics>». Concluir e
# adiar escrevem por CalDAV com a credencial da própria pessoa (a palavra-passe da caixa guardada pelo calendário
# da interface), e só dentro de /SOGo/dav/<a pessoa>/Calendar/.
def _url_mail(user):
    from orbit import marca
    return f"https://{marca._mail_do_tenant()}/SOGo/so/{user}/Calendar/view"


def _do_calendario(user, q=""):
    from orbit import agenda
    q = (q or "").strip().lower()
    out = []
    for t in agenda.tarefas(user):
        if q and q not in t["titulo"].lower():
            continue
        out.append({"tipo": "calendario", "id": f'{t["pasta"]}/{t["nome"]}', "titulo": t["titulo"], "estado": "",
                    "prioridade": t["prioridade"], "data": str(t["data"]) if t["data"] else None, "dono": "",
                    "calendario": t["calendario"], "descricao": t["descricao"], "abrir": _url_mail(user), "criada": t["criada"]})
    return out


def _vtodo_url(user, nome):
    import re
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}/[A-Za-z0-9._@-]{1,200}\.ics", nome or "") or ".." in nome:
        frappe.throw("Tarefa desconhecida.")
    from orbit.interface import calendario as C
    return C._abs(f"/SOGo/dav/{user}/Calendar/{nome}")


def _vtodo_alterar(nome, alterar):
    """Lê a VTODO da pessoa por CalDAV, aplica `alterar(vtodo)` e grava (If-Match: não pisa uma alteração feita
    entretanto no Orbit Mail ou no telemóvel)."""
    import icalendar
    from orbit.interface import calendario as C
    user = frappe.session.user
    url = _vtodo_url(user, nome)
    fonte = C._fonte(user)
    if fonte["tipo"] != "orbit" or not fonte["pwd"]:
        frappe.throw("Para concluir ou adiar aqui as tarefas do calendário, ligue primeiro o calendário em "
                     "«Calendário» (pede a palavra-passe da caixa uma vez). Também se faz no Orbit Mail.")
    r = C._pedido("GET", url, user, fonte["pwd"])
    if r.status_code in (401, 403):
        C._esquecer_fonte(user, fonte)
        frappe.throw("O Orbit Mail não aceitou a palavra-passe guardada. Ligue de novo o calendário em «Calendário».")
    if r.status_code == 404:
        frappe.throw("Esta tarefa já não existe no calendário.")
    r.raise_for_status()
    cal = icalendar.Calendar.from_ical(r.content)
    todos = [c for c in cal.walk("VTODO")]
    if not todos:
        frappe.throw("Isto não é uma tarefa do calendário.")
    from datetime import datetime, timezone
    for v in todos:
        alterar(v)
        agora = datetime.now(timezone.utc)
        for k in ("DTSTAMP", "LAST-MODIFIED"):
            if k in v:
                del v[k]
            v.add(k, agora)
    cab = {"Content-Type": "text/calendar; charset=utf-8"}
    if r.headers.get("ETag"):
        cab["If-Match"] = r.headers["ETag"]
    w = C._pedido("PUT", url, user, fonte["pwd"], cal.to_ical().decode(), cab)
    if w.status_code == 412:
        frappe.throw("A tarefa foi alterada entretanto no Orbit Mail. Atualize e tente de novo.")
    if w.status_code not in (200, 201, 204):
        frappe.throw(f"O calendário não gravou ({w.status_code}).")


def _vtodo_concluir(v):
    from datetime import datetime, timezone
    for k in ("STATUS", "PERCENT-COMPLETE", "COMPLETED"):
        if k in v:
            del v[k]
    v.add("STATUS", "COMPLETED")
    v.add("PERCENT-COMPLETE", 100)
    v.add("COMPLETED", datetime.now(timezone.utc))


def ordenar_do_dia(lista):
    """Ordem dos blocos «As minhas tarefas»: primeiro as com data (a mais antiga à frente), depois as sem data, a mais
    recente à frente — senão uma tarefa acabada de criar sem data ficava atrás das dezenas antigas e não se via."""
    com = sorted((t for t in lista if t["data"]), key=lambda t: t["data"])
    sem = sorted((t for t in lista if not t["data"]), key=lambda t: t.get("criada") or "", reverse=True)
    return com + sem


@frappe.whitelist(methods=["POST"])
def concluir(tipo: str, nome: str):
    _guarda()
    if tipo == "calendario":
        _vtodo_alterar(nome, _vtodo_concluir)
        return {"ok": True}
    if tipo == "crm":
        d = frappe.get_doc("CRM Task", nome)
        d.status = "Done"
    else:
        d = frappe.get_doc("Task", nome)
        d.status = "Completed"
    d.save()
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def criar(titulo: str, data: str = None, projeto: str = None, responsavel: str = None):
    _guarda()
    titulo = (titulo or "").strip()[:140]
    if not titulo:
        frappe.throw("Falta o título.")
    quem = responsavel or frappe.session.user
    if projeto:
        t = frappe.get_doc({"doctype": "Task", "subject": titulo, "project": projeto, "status": "Open",
                            "exp_end_date": data or None}).insert()
        from frappe.desk.form.assign_to import add as atribuir
        atribuir({"doctype": "Task", "name": t.name, "assign_to": [quem]})
        return {"ok": True, "id": t.name, "tipo": "projeto"}
    t = frappe.get_doc({"doctype": "CRM Task", "title": titulo, "status": "Todo", "priority": "Medium",
                        "due_date": data or None, "assigned_to": quem}).insert()
    return {"ok": True, "id": t.name, "tipo": "crm"}


@frappe.whitelist(methods=["POST"])
def mover(nome: str, estado: str):
    _guarda()
    if estado not in [e for e, _ in ESTADOS_PROJ]:
        frappe.throw("Estado desconhecido")
    t = frappe.get_doc("Task", nome)
    t.status = estado
    t.save()
    return {"ok": True}


@frappe.whitelist()
def projetos(estado: str = "Open", q: str = ""):
    _guarda()
    f = {"status": estado} if estado else {}
    q = (q or "").strip()
    linhas = frappe.get_list("Project", filters=f, fields=["name", "project_name", "status", "percent_complete", "expected_end_date",
                             "customer", "marca", "priority", "horas_orcamento", "actual_time", "modified"],
                             or_filters=[["project_name", "like", f"%{q}%"], ["customer", "like", f"%{q}%"]] if q else None,
                             order_by="modified desc", limit=300)
    if linhas:
        nomes = [p.name for p in linhas]
        cont = {}
        for r in frappe.db.sql("""select project, status, count(*) n from tabTask where project in %(p)s and is_group=0
                group by project, status""", {"p": tuple(nomes)}, as_dict=1):
            cont.setdefault(r.project, {})[r.status] = r.n
        for p in linhas:
            c = cont.get(p.name, {})
            p.abertas = sum(v for k, v in c.items() if k not in FEITAS_PROJ)
            p.atrasadas = c.get("Overdue", 0)
            p.concluidas = c.get("Completed", 0)
            p.total = sum(c.values())
            p.progresso = flt(p.percent_complete) or (round(100 * p.concluidas / p.total) if p.total else 0)
    return linhas


@frappe.whitelist()
def projeto(nome: str):
    _guarda()
    p = frappe.get_doc("Project", nome)
    p.check_permission("read")
    tarefas_ = frappe.get_list("Task", filters={"project": nome, "is_group": 0, "status": ["!=", "Template"]},
                               fields=["name", "subject", "status", "priority", "exp_start_date", "exp_end_date", "_assign", "completed_on", "ordem", "progress"],
                               order_by="ordem asc, exp_end_date asc", limit=1000)
    colunas = []
    for est, rot in ESTADOS_PROJ:
        cart = [{"id": t.name, "titulo": t.subject, "prioridade": PRIOR.get(t.priority, t.priority),
                 "data": str(getdate(t.exp_end_date)) if t.exp_end_date else None, "dono": _nome(_dono(t._assign)),
                 # lote 6 (25-11): início e progresso para o Gantt
                 "inicio": str(getdate(t.exp_start_date)) if t.exp_start_date else None, "progresso": flt(t.progress)}
                for t in tarefas_ if t.status == est]
        if est == "Completed":
            cart = cart[-30:]
        colunas.append({"estado": est, "rotulo": rot, "cartoes": cart})
    horas = flt(frappe.db.sql("select sum(hours) from `tabTimesheet Detail` where project=%s and docstatus=1", nome)[0][0])
    return {"nome": p.name, "titulo": p.project_name, "estado": p.status, "cliente": p.customer, "marca": p.marca,
            "progresso": flt(p.percent_complete), "fim": str(p.expected_end_date) if p.expected_end_date else None,
            "inicio": str(p.expected_start_date) if p.expected_start_date else None, "horas": horas,
            "horas_orcamento": flt(p.get("horas_orcamento")), "notas": p.notes or "", "colunas": colunas,
            "pode_editar": frappe.has_permission("Task", "write"), "classico": f"/app/project/{p.name}"}


# ── Fila de tarefas e lembretes (H10, 20-11-2026) ──────────────────────────────────────────────────────
def _fim_do_dia():
    from frappe.utils import add_to_date, get_datetime
    return add_to_date(get_datetime(nowdate()), days=1)


@frappe.whitelist()
def fila():
    """As minhas tarefas de hoje e atrasadas (CRM e projetos), pela ordem: atrasadas primeiro, depois prioridade."""
    _guarda()
    u = frappe.session.user
    fim = _fim_do_dia()
    pr = {"Urgent": 0, "High": 1, "Medium": 2, "Low": 3}
    out = []
    for t in frappe.get_list("CRM Task", filters={"assigned_to": u, "status": ["not in", FEITAS_CRM], "due_date": ["<", fim]},
                             fields=["name", "due_date", "priority"], limit=200):
        out.append({"tipo": "crm", "id": t.name, "d": str(t.due_date), "p": pr.get(t.priority, 2)})
    for t in frappe.get_list("Task", filters={"_assign": ["like", f'%"{u}"%'], "status": ["not in", FEITAS_PROJ],
                                              "exp_end_date": ["<", fim], "is_group": 0},
                             fields=["name", "exp_end_date", "priority"], limit=200):
        out.append({"tipo": "projeto", "id": t.name, "d": str(t.exp_end_date), "p": pr.get(t.priority, 2)})
    hoje = getdate(nowdate())
    prc = {"Urgente": 0, "Alta": 1, "Média": 2, "Baixa": 3}
    for t in _do_calendario(u):
        if t["data"] and getdate(t["data"]) <= hoje:
            out.append({"tipo": "calendario", "id": t["id"], "d": t["data"], "p": prc.get(t["prioridade"], 2)})
    out.sort(key=lambda x: (x["d"][:10], x["p"]))
    return out


@frappe.whitelist()
def detalhe(tipo: str, nome: str):
    """A tarefa e o resumo do registo a que pertence (para trabalhar sem sair da fila)."""
    _guarda()
    from orbit.interface.api import cronologia, ficha, _titulo
    if tipo == "calendario":
        t = next((x for x in _do_calendario(frappe.session.user) if x["id"] == nome), None)
        if not t:
            frappe.throw("Esta tarefa já não existe no calendário.")
        return {"tipo": tipo, "id": nome, "titulo": t["titulo"], "descricao": frappe.utils.escape_html(t["descricao"]).replace("\n", "<br>"),
                "data": t["data"] or "", "prioridade": t["prioridade"], "calendario": t["calendario"], "abrir": t["abrir"], "ref": None}
    if tipo == "crm":
        t = frappe.get_doc("CRM Task", nome)
        t.check_permission("read")
        out = {"tipo": tipo, "id": nome, "titulo": t.title, "descricao": t.description or "", "data": str(t.due_date or ""),
               "prioridade": PRIOR.get(t.priority, t.priority), "ref": [t.reference_doctype, t.reference_docname] if t.reference_docname else None}
    else:
        t = frappe.get_doc("Task", nome)
        t.check_permission("read")
        out = {"tipo": tipo, "id": nome, "titulo": t.subject, "descricao": t.description or "", "data": str(t.exp_end_date or ""),
               "prioridade": PRIOR.get(t.priority, t.priority), "projeto": t.project,
               "projeto_nome": frappe.db.get_value("Project", t.project, "project_name") if t.project else "", "ref": None}
    if out["ref"] and out["ref"][0] in ("Contact", "CRM Deal", "CRM Lead", "CRM Organization"):
        try:
            f = ficha(*out["ref"])
            c = cronologia(*out["ref"])
            out["registo"] = {"titulo": f["titulo"], "sub": f["sub"], "email": f["email_principal"], "telefone": f["telefone"],
                              "recentes": (c["passado"] or [])[:5]}
        except frappe.PermissionError:
            out["registo"] = None
    return out


@frappe.whitelist(methods=["POST"])
def adiar(tipo: str, nome: str, dias: int = 1):
    _guarda()
    from frappe.utils import add_days, get_datetime
    if tipo == "calendario":
        def _mudar(v):
            base = v.decoded("DUE") if "DUE" in v else None
            hoje = getdate(nowdate())
            if hasattr(base, "date"):
                base = base.date()
            nova = add_days(max(base or hoje, hoje), cint(dias))
            if "DUE" in v:
                del v["DUE"]
            if "DTSTART" in v and getdate(v.decoded("DTSTART")) > getdate(nova):
                del v["DTSTART"]
            v.add("DUE", getdate(nova))
        _vtodo_alterar(nome, _mudar)
        return {"ok": True}
    if tipo == "crm":
        d = frappe.get_doc("CRM Task", nome)
        base = get_datetime(d.due_date) if d.due_date else get_datetime(nowdate() + " 09:00:00")
        d.due_date = add_days(max(base, get_datetime(nowdate() + " 09:00:00")), cint(dias))
    else:
        d = frappe.get_doc("Task", nome)
        base = get_datetime(d.exp_end_date) if d.exp_end_date else get_datetime(nowdate())
        d.exp_end_date = add_days(max(base, get_datetime(nowdate())), cint(dias))
        if d.status == "Overdue":
            d.status = "Open"
    d.save()
    return {"ok": True}


def lembretes():
    """Cron de 15 em 15 min: aviso no sino a quem tem uma tarefa do CRM a chegar à hora marcada (uma vez por tarefa)."""
    from frappe.utils import add_to_date, now_datetime
    agora = now_datetime()
    for t in frappe.get_all("CRM Task", filters={"status": ["not in", FEITAS_CRM], "assigned_to": ["is", "set"],
                                                 "due_date": ["between", [add_to_date(agora, minutes=-15), add_to_date(agora, minutes=15)]]},
                            fields=["name", "title", "assigned_to", "due_date", "reference_doctype", "reference_docname"]):
        chave = f"orbit:lembrete:crm:{t.name}:{t.due_date}"
        if frappe.cache.get_value(chave):
            continue
        frappe.cache.set_value(chave, 1, expires_in_sec=3 * 86400)
        try:
            n = frappe.get_doc({"doctype": "Notification Log", "for_user": t.assigned_to, "type": "Alert",
                                "subject": f"Tarefa: {t.title}", "email_content": f"Para {frappe.utils.format_datetime(t.due_date, 'HH:mm')}",
                                "document_type": t.reference_doctype or "CRM Task",
                                "document_name": t.reference_docname or t.name}).insert(ignore_permissions=True)
            # 09-12-2026 (F7): o lembrete também no telemóvel de quem instalou o Orbit (interface/push.py)
            from orbit.interface.push import _subs
            if _subs(t.assigned_to):
                frappe.enqueue("orbit.interface.push._enviar_aviso", queue="short", nome=n.name, enqueue_after_commit=True)
        except Exception:  # noqa: BLE001
            frappe.log_error(title="orbit.interface.trabalho.lembretes")
    frappe.db.commit()


@frappe.whitelist()
def notificacoes():
    """O sino da interface: os avisos do Frappe da pessoa (tarefas, menções, atribuições)."""
    _guarda()
    ns = frappe.get_all("Notification Log", filters={"for_user": frappe.session.user}, fields=["name", "subject", "email_content",
                        "document_type", "document_name", "read", "creation", "type"], order_by="creation desc", limit=30)
    from frappe.utils import strip_html
    nomes = {"CRM Deal": "Negócio", "CRM Lead": "Lead", "Bilhete HD": "Ticket", "HD Ticket": "Ticket",
             "CRM Task": "Tarefa", "CRM Note": "Nota", "CRM Organization": "Empresa", "Contact": "Contacto",
             "ToDo": "Tarefa", "Event": "Evento"}
    for n in ns:
        n.subject = strip_html(n.subject or "")
        for en, pt in nomes.items():   # o Frappe põe o nome técnico do tipo de documento no texto
            n.subject = n.subject.replace(f" {en} ", f" {pt} ")
        n.email_content = strip_html(n.email_content or "")[:200]
    return {"por_ler": sum(1 for n in ns if not n.read), "itens": ns}


@frappe.whitelist(methods=["POST"])
def marcar_lidas():
    _guarda()
    frappe.db.set_value("Notification Log", {"for_user": frappe.session.user, "read": 0}, "read", 1, update_modified=False)
    return {"ok": True}
