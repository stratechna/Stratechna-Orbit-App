"""Desk (atendimento) dentro da interface /orbit — tickets, ficha, respostas e comentários (23-11-2026, pedido do Vítor).

Nada nosso por baixo: os mesmos `HD Ticket` do Helpdesk; responder usa `HD Ticket.reply_via_agent` e comentar
`HD Ticket.new_comment` (as mesmas funções que o ecrã do Helpdesk chama — SLA, avisos, emails e regras iguais);
a conversa vem de `helpdesk…hd_ticket.api.get_communications`; respostas-modelo = `HD Saved Reply`.
"""
from __future__ import annotations

import json

import frappe
from frappe.utils import add_days, cint, flt, now_datetime

ESTADOS_PT = {"Open": "Aberto", "Replied": "Respondido (à espera do cliente)", "Paused": "Em pausa", "Resolved": "Resolvido",
              "Closed": "Fechado"}
PRIORIDADES_PT = {"Urgent": "Urgente", "High": "Alta", "Medium": "Média", "Low": "Baixa"}
TIPOS_PT = {"Unspecified": "Não indicado", "Question": "Pergunta", "Bug": "Erro", "Incident": "Incidente"}
SLA_PT = {"First Response Due": "À espera da 1.ª resposta", "Resolution Due": "À espera da resolução", "Failed": "Prazo falhado",
          "Fulfilled": "Cumprido", "Paused": "Em pausa"}
_CAMPOS = ["name", "subject", "status", "priority", "ticket_type", "agent_group", "_assign", "raised_by", "contact", "customer",
           "opening_date", "modified", "response_by", "resolution_by", "first_responded_on", "agreement_status", "_seen"]


def _guarda():
    from orbit.interface.api import _guarda as g
    g()
    if not frappe.db.exists("DocType", "HD Ticket"):
        frappe.throw("O Desk não está instalado neste Orbit.")


def _resolvidos():
    if frappe.db.exists("DocType", "HD Ticket Status"):
        return frappe.get_all("HD Ticket Status", filters={"category": "Resolved"}, pluck="name") or ["Resolved", "Closed"]
    return ["Resolved", "Closed"]


def _nomes(sql: str, args=()) -> list:
    return [r[0] for r in frappe.db.sql(sql, args)] or ["-"]


def _filtros(vista: str):
    u = frappe.session.user
    fechados = _resolvidos()
    f = []
    # 07-12-2026 (Z1, plano §4): filas à esquerda como no Jira Service Management
    if vista == "espera_mim":
        abertos = [e for e in (frappe.get_all("HD Ticket Status", filters={"category": "Open"}, pluck="name")
                               if frappe.db.exists("DocType", "HD Ticket Status") else []) or ["Open"]]
        return [["status", "in", abertos], ["_assign", "like", f'%"{u}"%']]
    if vista == "prazo_curto":
        return [["name", "in", _nomes("""select name from `tabHD Ticket` where status not in %(f)s and _assign like %(u)s
            and ifnull(agreement_status,'') != 'Failed'
            and (case when first_responded_on is null then response_by else resolution_by end) between now() and now() + interval 4 hour""",
                                     {"f": fechados, "u": f'%"{u}"%'})]]
    if vista == "sem_responsavel":
        return [["name", "in", _nomes("select name from `tabHD Ticket` where status not in %(f)s and ifnull(_assign,'') in ('','[]')",
                                     {"f": fechados})]]
    if vista == "mencionado":
        return [["name", "in", _nomes("""select distinct document_name from `tabNotification Log` where for_user=%s
            and document_type='HD Ticket' and type='Mention' and ifnull(`read`,0)=0""", (u,))]]
    if vista == "resolvidos7":
        return [["status", "in", fechados], ["modified", ">=", frappe.utils.add_days(frappe.utils.nowdate(), -7)]]
    if vista == "abertos":
        f.append(["status", "not in", fechados])
    elif vista == "meus":
        f += [["status", "not in", fechados], ["_assign", "like", f'%"{u}"%']]
    elif vista == "sem_resposta":
        f += [["status", "not in", fechados], ["first_responded_on", "is", "not set"]]
    elif vista == "fora_prazo":
        f += [["status", "not in", fechados], ["agreement_status", "=", "Failed"]]
    elif vista == "resolvidos":
        f.append(["status", "in", fechados])
    return f


FILAS = ("meus", "espera_mim", "prazo_curto", "mencionado", "sem_responsavel", "fora_prazo", "abertos", "sem_resposta", "resolvidos7")


def _linha(t, nomes_user):
    try:
        resp = (json.loads(t.get("_assign") or "[]") or [None])[0]
    except ValueError:
        resp = None
    return {"name": t.name, "assunto": t.subject or "(sem assunto)", "estado": t.status, "estado_pt": ESTADOS_PT.get(t.status, t.status),
            "prioridade": t.priority, "prioridade_pt": PRIORIDADES_PT.get(t.priority, t.priority), "equipa": t.agent_group,
            "marca": t.get("orbit_marca"), "responsavel": resp, "responsavel_nome": nomes_user(resp) if resp else "",
            "cliente": t.contact or t.raised_by, "empresa": t.get("customer") or "", "email": t.raised_by, "aberto": t.opening_date, "atividade": t.modified,
            "prazo": t.resolution_by if t.first_responded_on else t.response_by, "sla": SLA_PT.get(t.agreement_status, t.agreement_status),
            "atrasado": bool(t.agreement_status == "Failed"),
            # lote 3 (25-11): «por ler» a negrito, como no Helpdesk (quem já abriu fica em _seen)
            "por_ler": frappe.session.user not in (t.get("_seen") or ""), "tipo": t.ticket_type,
            "pausa": _categoria(t.status) == "Paused"}


@frappe.whitelist()
def tickets(vista: str = "abertos", q: str = "", equipa: str = "", estado: str = "", prioridade: str = "", marca: str = "",
            pagina: int = 0, responsavel: str = "", tipo: str = "", cliente: str = "", desde: str = "", ate: str = "",
            ordem: str = "atividade"):
    _guarda()
    from orbit.interface.api import _nome_user
    meta = frappe.get_meta("HD Ticket")
    campos = _CAMPOS + (["orbit_marca"] if meta.has_field("orbit_marca") else [])
    f = _filtros(vista)
    if equipa:
        f.append(["agent_group", "=", equipa])
    if estado:
        f.append(["status", "=", estado])
    if prioridade:
        f.append(["priority", "=", prioridade])
    if marca and meta.has_field("orbit_marca"):
        f.append(["orbit_marca", "=", marca])
    # lote 3 (25-11): filtros e ordem como na lista do Helpdesk
    if responsavel:
        f.append(["_assign", "like", f'%"{responsavel}"%'] if responsavel != "-" else ["_assign", "in", ["", "[]", None]])
    if tipo:
        f.append(["ticket_type", "=", tipo])
    if cliente:
        f.append(["customer", "=", cliente])
    if desde:
        f.append(["opening_date", ">=", desde])
    if ate:
        f.append(["opening_date", "<=", ate])
    from orbit.interface.desk_mais import ORDENS
    ordem_sql = ORDENS.get(ordem, "modified desc")
    q = (q or "").strip()
    ou = [["subject", "like", f"%{q}%"], ["raised_by", "like", f"%{q}%"], ["name", "like", f"%{q}%"]] if q else None
    pg = max(cint(pagina), 0)
    linhas = frappe.get_list("HD Ticket", filters=f, or_filters=ou, fields=campos, order_by=ordem_sql,
                             limit_start=pg * 50, limit_page_length=51)
    contagens = {v: len(frappe.get_list("HD Ticket", filters=_filtros(v), pluck="name", limit=2000)) for v in FILAS}
    # por equipa (departamento), só os abertos
    por_equipa = {}
    for e in frappe.get_all("HD Team", pluck="name"):
        por_equipa[e] = len(frappe.get_list("HD Ticket", filters=_filtros("abertos") + [["agent_group", "=", e]], pluck="name", limit=2000))
    saida = [_linha(t, _nome_user) for t in linhas[:50]]
    # 07-12-2026: tempo já registado em cada ticket e o cronómetro da pessoa a contar
    nomes = [x["name"] for x in saida]
    if nomes:
        horas = dict(frappe.db.sql("""select t.custom_hd_ticket, sum(d.hours) from tabTimesheet t join `tabTimesheet Detail` d
            on d.parent=t.name where t.docstatus=1 and t.custom_hd_ticket in %s group by t.custom_hd_ticket""", (nomes,))) \
            if frappe.get_meta("Timesheet").has_field("custom_hd_ticket") else {}
        cron = {}
        if frappe.db.exists("DocType", "Orbit Cronometro"):
            for c in frappe.get_all("Orbit Cronometro", filters={"utilizador": frappe.session.user, "ref_doctype": "HD Ticket",
                                                                  "ref_name": ["in", nomes]}, fields=["ref_name", "pausado_em"]):
                cron[c.ref_name] = "a_correr" if not c.pausado_em else "pausa"
        for x in saida:
            x["horas"] = float(horas.get(x["name"]) or 0)
            x["cron"] = cron.get(x["name"], "")
    return {"linhas": saida, "mais": len(linhas) > 50, "contagens": contagens, "por_equipa": por_equipa}


@frappe.whitelist()
def metadados():
    _guarda()
    from orbit.interface.api import _nome_user
    meta = frappe.get_meta("HD Ticket")
    agentes = frappe.get_all("HD Agent", filters={"is_active": 1}, pluck="name") if frappe.db.exists("DocType", "HD Agent") else []
    marcas = [o for o in (meta.get_field("orbit_marca").options or "").split("\n") if o] if meta.has_field("orbit_marca") else []
    estados = frappe.get_all("HD Ticket Status", pluck="name") if frappe.db.exists("DocType", "HD Ticket Status") else list(ESTADOS_PT)
    # pela ordem da vida do ticket (barra de fases): abertos → em pausa/respondidos → resolvidos → fechados
    _cat = {"Open": 0, "Paused": 1, "Resolved": 2}
    _conhecidos = list(ESTADOS_PT)
    estados.sort(key=lambda e: (_cat.get(_categoria(e), 1), e == "Closed", _conhecidos.index(e) if e in _conhecidos else 99))
    return {"estados": [{"v": e, "r": ESTADOS_PT.get(e, e), "cat": _categoria(e)} for e in estados],
            "prioridades": [{"v": p, "r": PRIORIDADES_PT.get(p, p)} for p in frappe.get_all("HD Ticket Priority", pluck="name")],
            "tipos": _tipos(),
            "equipas": frappe.get_all("HD Team", pluck="name"), "marcas": marcas,
            "agentes": [{"v": a, "r": _nome_user(a)} for a in agentes],
            "respostas": frappe.get_all("HD Saved Reply", fields=["name", "title"], order_by="title asc", limit=200)
            if frappe.db.exists("DocType", "HD Saved Reply") else []}


@frappe.whitelist()
def ticket(nome: str):
    _guarda()
    from orbit.interface.api import _nome_user
    t = frappe.get_doc("HD Ticket", nome)
    t.check_permission("read")
    from helpdesk.helpdesk.doctype.hd_ticket.api import get_communications
    linha = []
    for c in get_communications(nome):
        linha.append({"tipo": "email", "id": c.name, "quando": c.communication_date or c.creation, "de": c.sender,
                      "quem": (c.user or {}).get("name") if isinstance(c.user, dict) else c.sender,
                      "para": c.recipients, "cc": c.cc, "html": c.content or "", "enviado": c.sent_or_received == "Sent",
                      "anexos": [{"nome": a.get("file_name"), "url": a.get("file_url")} for a in (c.attachments or [])]})
    for c in frappe.get_all("Comment", filters={"reference_doctype": "HD Ticket", "reference_name": nome, "comment_type": "Comment"},
                            fields=["name", "content", "owner", "creation"], order_by="creation asc"):
        linha.append({"tipo": "comentario", "id": c.name, "quando": c.creation, "quem": _nome_user(c.owner), "html": c.content or ""})
    linha.sort(key=lambda x: str(x["quando"] or ""))
    try:
        atrib = json.loads(t.get("_assign") or "[]")
    except ValueError:
        atrib = []
    contacto = None
    if t.contact and frappe.db.exists("Contact", t.contact):
        c = frappe.db.get_value("Contact", t.contact, ["name", "full_name", "email_id", "mobile_no", "phone", "company_name"], as_dict=True)
        contacto = c
    return {"name": t.name, "assunto": t.subject, "estado": t.status, "prioridade": t.priority, "tipo": t.ticket_type,
            "equipa": t.agent_group, "marca": t.get("orbit_marca"), "responsaveis": [{"v": a, "r": _nome_user(a)} for a in atrib],
            "email": t.raised_by, "contacto": contacto, "cliente": t.customer, "aberto": t.opening_date,
            "resposta_ate": t.response_by, "resolucao_ate": t.resolution_by, "primeira_resposta": t.first_responded_on,
            "sla": SLA_PT.get(t.agreement_status, t.agreement_status), "atrasado": t.agreement_status == "Failed",
            "linha": linha, "pode_editar": bool(frappe.has_permission("HD Ticket", "write", t)),
            # 23-11-2026: resolução, inquérito e avaliação do cliente (plano do Desk)
            "categoria": _categoria(t.status), "resolucao": t.get("resolution_details") or "",
            "inquerito": t.get("orbit_inquerito") or "", "avaliacao": t.get("feedback_rating"),
            "avaliacao_texto": t.get("feedback_extra") or ""}


@frappe.whitelist(methods=["POST"])
def responder(nome: str, html: str, cc: str = "", bcc: str = ""):
    _guarda()
    t = frappe.get_doc("HD Ticket", nome)
    t.check_permission("write")
    t.reply_via_agent(message=html, cc=cc or None, bcc=bcc or None)
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def comentar(nome: str, html: str):
    _guarda()
    t = frappe.get_doc("HD Ticket", nome)
    t.check_permission("write")
    t.new_comment(html)
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def mudar(nome: str, campo: str, valor: str = ""):
    _guarda()
    if campo not in ("status", "priority", "ticket_type", "agent_group", "orbit_marca"):
        frappe.throw("Campo não editável.")
    t = frappe.get_doc("HD Ticket", nome)
    t.check_permission("write")
    t.set(campo, valor or None)
    t.save()
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def atribuir(nome: str, agente: str = ""):
    _guarda()
    t = frappe.get_doc("HD Ticket", nome)
    t.check_permission("write")
    from frappe.desk.form.assign_to import remove
    try:
        atuais = json.loads(t.get("_assign") or "[]")
    except ValueError:
        atuais = []
    for a in atuais:
        if a != agente:
            remove("HD Ticket", nome, a)
    if agente and agente not in atuais:
        t.assign_agent(agente)
    return {"ok": True}


@frappe.whitelist()
def resposta_modelo(nome: str, ticket: str):
    """O texto de uma resposta-modelo já preenchido para o ticket (a mesma função do Helpdesk)."""
    _guarda()
    from helpdesk.api.saved_replies import get_rendered_saved_reply
    return get_rendered_saved_reply(ticket_id=ticket, saved_reply_id=nome)


# ══ D1–D4 do plano do Desk (docs/PLANO-DESK-TICKETS.md, 23-11-2026) ════════════════════════════════════════════════
ORDEM = ["Open", "Replied", "Resolved", "Closed"]


def _categoria(estado: str) -> str:
    return frappe.db.get_value("HD Ticket Status", estado, "category") or ("Resolved" if estado in ("Resolved", "Closed") else "Open")


# ── K1: funil ─────────────────────────────────────────────────────────────────────────────────────────────────────
@frappe.whitelist()
def funil(equipa: str = "", marca: str = "", prioridade: str = "", q: str = "", meus: int = 0):
    """Os tickets por estado. Resolvidos/fechados só os dos últimos 14 dias (o funil é do trabalho em curso)."""
    _guarda()
    from orbit.interface.api import _nome_user
    meta = frappe.get_meta("HD Ticket")
    campos = _CAMPOS + (["orbit_marca"] if meta.has_field("orbit_marca") else [])
    estados = frappe.get_all("HD Ticket Status", pluck="name") if frappe.db.exists("DocType", "HD Ticket Status") else ORDEM
    estados = sorted(estados, key=lambda e: ORDEM.index(e) if e in ORDEM else 2)
    f = [["status", "in", [e for e in estados if _categoria(e) != "Resolved"]]]
    f2 = [["status", "in", [e for e in estados if _categoria(e) == "Resolved"]], ["modified", ">", add_days(now_datetime(), -14)]]
    extra = []
    if equipa:
        extra.append(["agent_group", "=", equipa])
    if prioridade:
        extra.append(["priority", "=", prioridade])
    if marca and meta.has_field("orbit_marca"):
        extra.append(["orbit_marca", "=", marca])
    if cint(meus):
        extra.append(["_assign", "like", f'%"{frappe.session.user}"%'])
    q = (q or "").strip()
    ou = [["subject", "like", f"%{q}%"], ["raised_by", "like", f"%{q}%"], ["name", "like", f"%{q}%"]] if q else None
    linhas = []
    for filtros in (f, f2):
        linhas += frappe.get_list("HD Ticket", filters=filtros + extra, or_filters=ou, fields=campos, order_by="modified desc", limit=300)
    colunas = [{"v": e, "r": ESTADOS_PT.get(e, e), "cat": _categoria(e), "tickets": []} for e in estados]
    por = {c["v"]: c for c in colunas}
    for t in linhas:
        if t.status in por:
            por[t.status]["tickets"].append(_linha(t, _nome_user))
    return {"colunas": colunas}


# ── K5: mudança de estado com descrição (e o resto das propriedades) ──────────────────────────────────────────────
@frappe.whitelist(methods=["POST"])
def mudar_estado(nome: str, estado: str, nota: str = ""):
    """Muda o estado. Para Resolvido/Fechado é obrigatória a descrição da resolução (fica em `resolution_details`);
    cada mudança fica na conversa interna («Aberto → Resolvido: …»)."""
    _guarda()
    t = frappe.get_doc("HD Ticket", nome)
    t.check_permission("write")
    antes = t.status
    if estado == antes:
        return {"ok": True}
    nota = (nota or "").strip()
    if _categoria(estado) == "Resolved" and not nota and not (t.get("resolution_details") or "").strip():
        frappe.throw("Descreva a resolução para fechar o ticket.")
    if _categoria(estado) == "Resolved" and nota:
        t.resolution_details = frappe.utils.escape_html(nota).replace("\n", "<br>")
    t.status = estado
    t.save()
    texto = f"Estado: {ESTADOS_PT.get(antes, antes)} → {ESTADOS_PT.get(estado, estado)}" + (f" — {nota}" if nota else "")
    frappe.get_doc({"doctype": "Comment", "comment_type": "Comment", "reference_doctype": "HD Ticket", "reference_name": nome,
                    "content": f"<p><b>{frappe.utils.escape_html(texto)}</b></p>"}).insert(ignore_permissions=True)
    return {"ok": True}


# ── K3: tempo (o mesmo livro de horas do Tempo do Orbit: Timesheet com custom_hd_ticket) ──────────────────────────
@frappe.whitelist()
def tempo(nome: str):
    _guarda()
    linhas = frappe.db.sql("""select d.from_time, d.hours, d.description, t.user, t.name ts from tabTimesheet t
        join `tabTimesheet Detail` d on d.parent=t.name where t.docstatus=1 and t.custom_hd_ticket=%s
        order by d.from_time desc limit 30""", (nome,), as_dict=1)
    from orbit.interface.api import _nome_user
    for l in linhas:
        l.quem = _nome_user(l.user)
    return {"total": sum(flt(l.hours) for l in linhas), "linhas": linhas}


@frappe.whitelist(methods=["POST"])
def registar_tempo(nome: str, horas: float, descricao: str = "", faturavel: int = 1):
    _guarda()
    from orbit.desk_clientes import exigir_cliente
    exigir_cliente(nome)
    from orbit.interface.tempo import registar
    return registar(data=frappe.utils.nowdate(), horas=horas, descricao=descricao or f"Ticket #{nome}", ticket=nome, faturavel=faturavel)


# ── K4: checklist por ticket e modelos ────────────────────────────────────────────────────────────────────────────
CHAVE_MODELOS = "orbit_desk_checklists"


def _modelos() -> list:
    try:
        return json.loads(frappe.db.get_default(CHAVE_MODELOS) or "[]")
    except ValueError:
        return []


@frappe.whitelist()
def checklist(nome: str):
    _guarda()
    t = frappe.get_doc("HD Ticket", nome)
    t.check_permission("read")
    try:
        itens = json.loads(t.get("orbit_checklist") or "[]")
    except ValueError:
        itens = []
    return {"itens": itens, "modelos": [{"nome": m.get("nome"), "tipo": m.get("tipo"), "n": len(m.get("itens") or [])} for m in _modelos()]}


@frappe.whitelist(methods=["POST"])
def gravar_checklist(nome: str, itens: str):
    _guarda()
    t = frappe.get_doc("HD Ticket", nome)
    t.check_permission("write")
    lst = []
    for i in json.loads(itens or "[]")[:100]:
        txt = str(i.get("t") or "").strip()[:300]
        if txt:
            lst.append({"t": txt, "feito": bool(i.get("feito")), "por": i.get("por") or "", "em": i.get("em") or ""})
    frappe.db.set_value("HD Ticket", nome, "orbit_checklist", json.dumps(lst, ensure_ascii=False), update_modified=False)
    return {"ok": True, "itens": lst}


@frappe.whitelist(methods=["POST"])
def aplicar_modelo(nome: str, modelo: str):
    _guarda()
    m = next((x for x in _modelos() if x.get("nome") == modelo), None)
    if not m:
        frappe.throw("Modelo inexistente.")
    atual = checklist(nome)["itens"]
    ja = {i["t"] for i in atual}
    atual += [{"t": t, "feito": False} for t in m.get("itens") or [] if t not in ja]
    return gravar_checklist(nome, json.dumps(atual))


@frappe.whitelist()
def modelos_checklist():
    _guarda()
    return {"modelos": _modelos(), "tipos": frappe.get_all("HD Ticket Type", pluck="name")}


@frappe.whitelist(methods=["POST"])
def gravar_modelos_checklist(modelos: str):
    _guarda()
    frappe.only_for("System Manager")
    lst = []
    for m in json.loads(modelos or "[]"):
        n = str(m.get("nome") or "").strip()[:80]
        itens = [str(x).strip()[:300] for x in (m.get("itens") or []) if str(x).strip()]
        if n and itens:
            lst.append({"nome": n, "tipo": m.get("tipo") or "", "itens": itens})
    frappe.db.set_default(CHAVE_MODELOS, json.dumps(lst, ensure_ascii=False))
    return {"ok": True}


def checklist_automatica(doc, method=None):
    """HD Ticket (insert e mudança de tipo): o modelo do tipo entra sozinho se a checklist estiver vazia."""
    if not doc.get("ticket_type") or (doc.get("orbit_checklist") or "").strip() not in ("", "[]"):
        return
    m = next((x for x in _modelos() if x.get("tipo") == doc.ticket_type), None)
    if m:
        doc.orbit_checklist = json.dumps([{"t": t, "feito": False} for t in m["itens"]], ensure_ascii=False)


# ── K6–K8: automatismos do ticket (inquérito, reaberto, sem resposta) ─────────────────────────────────────────────
JANELA_REABRIR = 14   # dias


def instalar():
    """after_migrate: campos do Orbit no HD Ticket."""
    if not frappe.db.exists("DocType", "HD Ticket"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    create_custom_fields({"HD Ticket": [
        {"fieldname": "orbit_checklist", "label": "Checklist (Orbit)", "fieldtype": "Long Text", "hidden": 1, "insert_after": "description"},
        {"fieldname": "orbit_inquerito", "label": "Inquérito (Orbit)", "fieldtype": "Data", "hidden": 1, "read_only": 1, "insert_after": "orbit_checklist"},
        {"fieldname": "orbit_aviso_sem_resposta", "label": "Aviso sem resposta (Orbit)", "fieldtype": "Check", "hidden": 1, "read_only": 1, "insert_after": "orbit_inquerito"},
    ], "HD Ticket Type": [
        # 07-12-2026 (Z5): o departamento por omissão de cada tipo de pedido
        {"fieldname": "orbit_equipa", "label": "Departamento por omissão", "fieldtype": "Link", "options": "HD Team", "insert_after": "priority"},
        # 10-12-2026 (Centro de ajuda, C0): a área do Centro de ajuda dos sites a que o tipo pertence
        {"fieldname": "orbit_area", "label": "Área do Centro de ajuda", "fieldtype": "Link", "options": "Area de Suporte", "insert_after": "orbit_equipa"},
    ]}, update=True)
    campo_do_tempo()


def campo_do_tempo():
    """29-12-2026: a ligação da folha de horas ao ticket. Só existia onde alguém a tinha criado (Stratechna, à mão; VELA, pela
    app Tempo): na JF o quadro do tempo do ticket e o ecrã Tempo davam erro. Onde já existe não se toca (mesmo nome e
    forma que em orbit_tempo/instalar.py). A actividade é a que orbit/interface/tempo.py usa nas horas de um ticket."""
    if not frappe.db.exists("DocType", "Timesheet"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    if not frappe.db.exists("Custom Field", "Timesheet-custom_hd_ticket"):
        create_custom_fields({"Timesheet": [{"fieldname": "custom_hd_ticket", "label": "Ticket", "fieldtype": "Link",
                                             "options": "HD Ticket", "insert_after": "customer"}]}, ignore_validate=True)
    if not frappe.db.exists("Activity Type", "Apoio ao cliente"):
        frappe.get_doc({"doctype": "Activity Type", "activity_type": "Apoio ao cliente"}).insert(ignore_permissions=True)


def _avisar(user: str, assunto: str, nome: str, texto: str = ""):
    if not user:
        return
    frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "subject": assunto,
                    "email_content": texto, "document_type": "HD Ticket", "document_name": nome}).insert(ignore_permissions=True)


def _responsaveis(doc) -> list:
    try:
        return json.loads(doc.get("_assign") or "[]")
    except ValueError:
        return []


def ticket_gravado(doc, method=None):
    """HD Ticket on_update: resolvido → inquérito pendente (uma vez); reaberto → aviso ao responsável."""
    antes = doc.get_doc_before_save()
    if not antes or antes.status == doc.status:
        return
    if _categoria(doc.status) == "Resolved" and not doc.get("orbit_inquerito"):
        frappe.db.set_value("HD Ticket", doc.name, "orbit_inquerito", "pendente", update_modified=False)
    if _categoria(antes.status) == "Resolved" and _categoria(doc.status) != "Resolved":
        quem = doc.flags.get("reopened_by") or "o cliente"
        for u in _responsaveis(doc):
            _avisar(u, f"Ticket #{doc.name} reaberto por {quem}", doc.name, doc.subject or "")


def ticket_antes(doc, method=None):
    """HD Ticket validate: resposta do cliente a um ticket resolvido há mais de 14 dias não o reabre — nasce um novo,
    ligado (como no HubSpot)."""
    if doc.is_new() or not doc.flags.get("reopened_by"):
        return
    antes = doc.get_doc_before_save()
    if not antes or _categoria(antes.status) != "Resolved":
        return
    fim = antes.get("resolution_date") or antes.modified
    if fim and frappe.utils.date_diff(now_datetime(), fim) > JANELA_REABRIR:
        doc.status = antes.status
        frappe.enqueue("orbit.interface.desk._ticket_seguimento", queue="short", nome=doc.name, enqueue_after_commit=True)


def _ticket_seguimento(nome: str):
    t = frappe.get_doc("HD Ticket", nome)
    c = frappe.get_all("Communication", filters={"reference_doctype": "HD Ticket", "reference_name": nome, "sent_or_received": "Received"},
                       fields=["content", "subject"], order_by="creation desc", limit=1)
    novo = frappe.get_doc({"doctype": "HD Ticket", "subject": f"Seguimento de #{nome}: {t.subject}"[:140], "raised_by": t.raised_by,
                           "description": (c[0].content if c else "") + f"<p><i>Resposta ao ticket #{nome}, resolvido há mais de {JANELA_REABRIR} dias.</i></p>",
                           "agent_group": t.agent_group, "ticket_type": t.ticket_type})
    if t.meta.has_field("orbit_marca"):
        novo.orbit_marca = t.get("orbit_marca")
    novo.insert(ignore_permissions=True)
    frappe.db.commit()


def sem_resposta():
    """Scheduler (de hora a hora): ticket aberto há mais de 1 dia sem 1.ª resposta → aviso ao responsável (uma vez)."""
    if not frappe.db.exists("DocType", "HD Ticket") or not frappe.get_meta("HD Ticket").has_field("orbit_aviso_sem_resposta"):
        return
    for t in frappe.get_all("HD Ticket", filters={"first_responded_on": ["is", "not set"], "orbit_aviso_sem_resposta": 0,
                                                  "status": ["in", ["Open"]], "creation": ["<", add_days(now_datetime(), -1)]},
                            fields=["name", "subject", "_assign"], limit=200):
        for u in json.loads(t._assign or "[]"):
            _avisar(u, f"Ticket #{t.name} sem resposta há mais de 1 dia", t.name, t.subject or "")
        frappe.db.set_value("HD Ticket", t.name, "orbit_aviso_sem_resposta", 1, update_modified=False)
    frappe.db.commit()


# ── K7: inquérito de satisfação (email em dia útil 08–19, ligação de uso único) ───────────────────────────────────
NOTAS = {"bom": (1.0, "Bom"), "razoavel": (0.6, "Razoável"), "mau": (0.2, "Mau")}


def _token(nome: str) -> str:
    import hashlib
    import hmac
    chave = (frappe.local.conf.get("encryption_key") or frappe.local.site).encode()
    return hmac.new(chave, f"inquerito:{nome}".encode(), hashlib.sha256).hexdigest()[:32]


def _dia_util() -> bool:
    from zoneinfo import ZoneInfo
    from datetime import datetime
    agora = datetime.now(ZoneInfo("Europe/Lisbon"))
    return agora.weekday() < 5 and 8 <= agora.hour < 19


# 09-12-2026 (F4 do levantamento dos fluxos): o inquérito na língua do cliente e pela caixa da marca do ticket
TEXTOS = {
    "pt": {"assunto": "Como correu? Pedido #{n}", "ola": "Olá,",
           "resolvido": "O seu pedido <b>#{n} — {a}</b> foi dado como resolvido. Como correu?",
           "reabrir": "Se o problema não ficou resolvido, <a href=\"{u}\">reabra o pedido aqui</a> — ou responda a este email.",
           "notas": {"bom": "Bom", "razoavel": "Razoável", "mau": "Mau"},
           "titulo": "Como correu?", "pedido": "Pedido", "invalida": "Ligação inválida",
           "invalida_txt": "Esta ligação já não é válida. Se precisar, responda ao último email do pedido.",
           "acrescentar": "Quer acrescentar alguma coisa? (opcional)", "ja": "Obrigado — já tínhamos a sua avaliação.",
           "nao_resolvido": "O problema não ficou resolvido — reabrir o pedido", "enviar": "Enviar",
           "ok_reaberto": "Obrigado. O pedido foi reaberto e vamos voltar a ele.", "ok": "Obrigado pela sua avaliação.",
           "falhou": "Não foi possível enviar. Tente outra vez."},
    "en": {"assunto": "How did it go? Request #{n}", "ola": "Hello,",
           "resolvido": "Your request <b>#{n} — {a}</b> has been marked as resolved. How did it go?",
           "reabrir": "If the problem was not solved, <a href=\"{u}\">reopen the request here</a> — or reply to this email.",
           "notas": {"bom": "Good", "razoavel": "Fair", "mau": "Poor"},
           "titulo": "How did it go?", "pedido": "Request", "invalida": "Invalid link",
           "invalida_txt": "This link is no longer valid. If you need help, reply to the last email about your request.",
           "acrescentar": "Anything you would like to add? (optional)", "ja": "Thank you — we already have your rating.",
           "nao_resolvido": "The problem was not solved — reopen the request", "enviar": "Send",
           "ok_reaberto": "Thank you. The request has been reopened and we will get back to it.", "ok": "Thank you for your rating.",
           "falhou": "It was not possible to send. Please try again."},
    "es": {"assunto": "¿Hemos resuelto tu consulta? Solicitud #{n}", "ola": "Hola:",
           "resolvido": "Tu solicitud <b>#{n} — {a}</b> se ha dado por resuelta. ¿Hemos resuelto tu consulta? ¿Podemos ayudarte en algo más?",
           "reabrir": "Si el problema no se ha resuelto, <a href=\"{u}\">vuelve a abrir la solicitud aquí</a> o responde a este correo.",
           "notas": {"bom": "Bien", "razoavel": "Regular", "mau": "Mal"},
           "titulo": "¿Hemos resuelto tu consulta?", "pedido": "Solicitud", "invalida": "Enlace no válido",
           "invalida_txt": "Este enlace ya no es válido. Si lo necesitas, responde al último correo de la solicitud.",
           "acrescentar": "¿Podemos ayudarte en algo más? Cuéntanos (opcional)", "ja": "Gracias: ya teníamos tu valoración.",
           "nao_resolvido": "El problema no se ha resuelto: volver a abrir la solicitud", "enviar": "Enviar",
           "ok_reaberto": "Gracias. La solicitud se ha vuelto a abrir y la retomaremos.", "ok": "Gracias por tu valoración.",
           "falhou": "No ha sido posible enviar. Inténtalo de nuevo."},
    "fr": {"assunto": "Comment cela s'est-il passé ? Demande n° {n}", "ola": "Bonjour,",
           "resolvido": "Votre demande <b>n° {n} — {a}</b> a été marquée comme résolue. Comment cela s'est-il passé ?",
           "reabrir": "Si le problème n'est pas résolu, <a href=\"{u}\">rouvrez la demande ici</a> ou répondez à cet e-mail.",
           "notas": {"bom": "Bien", "razoavel": "Moyen", "mau": "Mauvais"},
           "titulo": "Comment cela s'est-il passé ?", "pedido": "Demande", "invalida": "Lien non valide",
           "invalida_txt": "Ce lien n'est plus valide. Si besoin, répondez au dernier e-mail concernant votre demande.",
           "acrescentar": "Souhaitez-vous ajouter quelque chose ? (facultatif)", "ja": "Merci, nous avions déjà votre avis.",
           "nao_resolvido": "Le problème n'est pas résolu — rouvrir la demande", "enviar": "Envoyer",
           "ok_reaberto": "Merci. La demande a été rouverte et nous allons la reprendre.", "ok": "Merci pour votre avis.",
           "falhou": "L'envoi n'a pas abouti. Veuillez réessayer."},
}
_TLD = {"pt": "pt", "br": "pt", "es": "es", "mx": "es", "ar": "es", "fr": "fr", "be": "fr", "lu": "fr",
        "uk": "en", "ie": "en", "us": "en", "au": "en"}


def lingua_cliente(email: str | None) -> str:
    """A língua do cliente: a da ficha (contacto ou lead, campo do consentimento), senão o domínio do país, senão pt."""
    from orbit.lingua import normalizar
    e = (email or "").strip().lower()
    if not e:
        return "pt"
    for dt, filtro in (("Contact", None), ("CRM Lead", {"email": e})):
        if not frappe.db.exists("DocType", dt) or not frappe.get_meta(dt).has_field("mkt_idioma"):
            continue
        if dt == "Contact":
            c = frappe.db.get_value("Contact Email", {"email_id": e, "parenttype": "Contact"}, "parent")
            v = c and frappe.db.get_value("Contact", c, "mkt_idioma")
        else:
            v = frappe.db.get_value(dt, filtro, "mkt_idioma")
        if normalizar(v):
            return normalizar(v)
    return _TLD.get(e.rsplit(".", 1)[-1], "pt")


CAMPO_DESK = "orbit_email_desk"


def conta_do_ticket(t) -> str | None:
    """15-12-2026: a caixa (Email Account) de onde o Desk responde a este ticket, em qualquer tenant — 1.º a caixa do Desk da
    marca do ticket (`Brand.orbit_email_desk`), depois a caixa por onde o ticket entrou, depois a caixa das propostas da marca
    (`orbit_email_envio`). Só caixas com envio ligado. None = a conta de saída por omissão."""
    marca = t.get("orbit_marca")
    from orbit.envio_marca import conta_de_envio   # 31-12-2026: com a regra ligada, só a caixa da marca
    da_marca = conta_de_envio("HD Ticket", t.get("name"))
    if da_marca:
        return da_marca.name
    meta = frappe.get_meta("Brand")
    emails, contas = [], []
    if marca and meta.has_field(CAMPO_DESK):
        emails.append(frappe.db.get_value("Brand", marca, CAMPO_DESK))
    if t.get("email_account"):
        contas.append(t.email_account)
    if marca and meta.has_field("orbit_email_envio"):
        emails.append(frappe.db.get_value("Brand", marca, "orbit_email_envio"))
    ordem = []
    if emails[:1] and emails[0]:
        ordem += frappe.get_all("Email Account", filters={"email_id": emails[0], "enable_outgoing": 1}, pluck="name")
    ordem += contas
    for em in emails[1:]:
        if em:
            ordem += frappe.get_all("Email Account", filters={"email_id": em, "enable_outgoing": 1}, pluck="name")
    for c in ordem:
        v = frappe.db.get_value("Email Account", c, ["email_id", "enable_outgoing"], as_dict=True)
        if v and v.enable_outgoing and v.email_id:
            return c
    return None


def remetente_do_ticket(t) -> str | None:
    """A caixa de `conta_do_ticket`, com o nome da marca à frente."""
    c = conta_do_ticket(t)
    if not c:
        return None   # a conta de saída por omissão
    email = frappe.db.get_value("Email Account", c, "email_id")
    return f"{t.get('orbit_marca') or c} <{email}>"


def enviar_inqueritos():
    """Scheduler (de 15 em 15 min): os inquéritos pendentes saem só em dia útil, das 08 às 19 (regra da casa)."""
    if not frappe.db.exists("DocType", "HD Ticket") or not frappe.get_meta("HD Ticket").has_field("orbit_inquerito") or not _dia_util():
        return
    base = frappe.utils.get_url().rstrip("/").replace("http://", "https://")
    campos = ["name", "subject", "raised_by"] + [c for c in ("email_account", "orbit_marca") if frappe.get_meta("HD Ticket").has_field(c)]
    for t in frappe.get_all("HD Ticket", filters={"orbit_inquerito": "pendente"}, fields=campos, limit=50):
        if not t.raised_by or "noreply" in t.raised_by.lower() or "no-reply" in t.raised_by.lower():
            frappe.db.set_value("HD Ticket", t.name, "orbit_inquerito", "sem-destino", update_modified=False)
            continue
        ln = lingua_cliente(t.raised_by)
        tx = TEXTOS[ln]
        url = f"{base}/satisfacao?t={t.name}&k={_token(t.name)}&l={ln}"
        botoes = "".join(f'<a href="{url}&n={k}" style="display:inline-block;margin:0 6px 8px 0;padding:10px 16px;border-radius:8px;'
                         f'background:#f1f3f5;color:#161a1d;text-decoration:none;font-weight:600">{tx["notas"][k]}</a>' for k in NOTAS)
        corpo = (f"<p>{tx['ola']}</p><p>{tx['resolvido'].format(n=t.name, a=frappe.utils.escape_html(t.subject or ''))}</p>"
                 f"<p>{botoes}</p><p>{tx['reabrir'].format(u=url + '&reabrir=1')}</p>")
        try:
            frappe.sendmail(recipients=[t.raised_by], subject=tx["assunto"].format(n=t.name), message=corpo,
                            sender=remetente_do_ticket(t),
                            reference_doctype="HD Ticket", reference_name=t.name, delayed=False)
            frappe.db.set_value("HD Ticket", t.name, "orbit_inquerito", "enviado", update_modified=False)
        except Exception:  # noqa: BLE001
            frappe.log_error(title=f"Orbit Desk: inquérito #{t.name}")
    frappe.db.commit()


@frappe.whitelist(allow_guest=True, methods=["POST"])
def responder_inquerito(t: str, k: str, nota: str = "", comentario: str = "", reabrir: int = 0):
    import hmac
    if not frappe.db.exists("HD Ticket", t) or not hmac.compare_digest(_token(t), k or ""):
        frappe.throw("Ligação inválida.", frappe.PermissionError)
    tk = frappe.get_doc("HD Ticket", t)
    comentario = (comentario or "").strip()[:2000]
    if nota in NOTAS and tk.get("orbit_inquerito") != "respondido":
        tk.db_set("feedback_rating", NOTAS[nota][0], update_modified=False)
        if comentario:
            tk.db_set("feedback_extra", comentario, update_modified=False)
        tk.db_set("orbit_inquerito", "respondido", update_modified=False)
        frappe.get_doc({"doctype": "Comment", "comment_type": "Comment", "reference_doctype": "HD Ticket", "reference_name": t,
                        "content": f"<p><b>Inquérito: {NOTAS[nota][1]}</b>{' — ' + frappe.utils.escape_html(comentario) if comentario else ''}</p>"}
                       ).insert(ignore_permissions=True)
    if cint(reabrir) or nota == "mau":
        fim = tk.get("resolution_date") or tk.modified
        if _categoria(tk.status) == "Resolved" and frappe.utils.date_diff(now_datetime(), fim) <= JANELA_REABRIR:
            tk.flags.ignore_permissions = True
            tk.flags.reopened_by = tk.raised_by
            tk.status = "Open"
            tk.save(ignore_permissions=True)
            frappe.get_doc({"doctype": "Comment", "comment_type": "Comment", "reference_doctype": "HD Ticket", "reference_name": t,
                            "content": f"<p><b>Reaberto pelo cliente</b>{' — ' + frappe.utils.escape_html(comentario) if comentario else ''}</p>"}
                           ).insert(ignore_permissions=True)
    frappe.db.commit()
    return {"ok": True}


# ── Z5 (07-12-2026): tipos de pedido como no Jira — descrição, prioridade e departamento por omissão ────────────────────
def _tipos(todos: bool = False) -> list:
    if not frappe.db.exists("DocType", "HD Ticket Type"):
        return []
    meta = frappe.get_meta("HD Ticket Type")
    campos = ["name", "description", "priority", "disabled"] + [c for c in ("orbit_equipa", "orbit_area") if meta.has_field(c)]
    f = {} if todos else {"disabled": 0}
    modelos = {m.get("tipo"): len(m.get("itens") or []) for m in _modelos() if m.get("tipo")}
    out = []
    for t in frappe.get_all("HD Ticket Type", filters=f, fields=campos, order_by="name asc"):
        out.append({"v": t.name, "r": TIPOS_PT.get(t.name, t.name), "descricao": t.description or "", "prioridade": t.priority or "",
                    "equipa": t.get("orbit_equipa") or "", "area": t.get("orbit_area") or "", "desligado": int(t.disabled or 0), "pontos": modelos.get(t.name, 0)})
    return out


@frappe.whitelist()
def tipos_pedido():
    _guarda()
    return {"tipos": _tipos(True), "equipas": frappe.get_all("HD Team", pluck="name"), "areas": _areas(True),
            "marcas": frappe.get_all("Brand", pluck="name", order_by="name asc"),
            "prioridades": [{"v": p, "r": PRIORIDADES_PT.get(p, p)} for p in frappe.get_all("HD Ticket Priority", pluck="name")]}


@frappe.whitelist(methods=["POST"])
def gravar_tipo_pedido(nome: str, descricao: str = "", prioridade: str = "", equipa: str = "", desligado: int = 0, area: str = None):
    _guarda()
    if "System Manager" not in frappe.get_roles() and "Agent Manager" not in frappe.get_roles():
        frappe.throw("Só quem gere o Desk muda os tipos de pedido.", frappe.PermissionError)
    nome = (nome or "").strip()[:140]
    if not nome:
        frappe.throw("Dê um nome ao tipo de pedido.")
    d = frappe.get_doc("HD Ticket Type", nome) if frappe.db.exists("HD Ticket Type", nome) else frappe.new_doc("HD Ticket Type")
    if d.is_new():
        d.name = nome
        if d.meta.has_field("name"):
            d.set("name", nome)
    d.description = descricao
    d.priority = prioridade if prioridade and frappe.db.exists("HD Ticket Priority", prioridade) else None
    d.disabled = cint(desligado)
    if d.meta.has_field("orbit_equipa"):
        d.orbit_equipa = equipa if equipa and frappe.db.exists("HD Team", equipa) else None
    if area is not None and d.meta.has_field("orbit_area"):
        d.orbit_area = area if area and frappe.db.exists("Area de Suporte", area) else None
    if d.is_new():
        d.insert(ignore_permissions=True, set_name=nome)
    else:
        d.save(ignore_permissions=True)
    return tipos_pedido()


# ── Centro de ajuda (10-12-2026, C0): áreas de pedido como no Jira — juntam tipos, por marca ─────────────────────────────
# Destaque no Centro de ajuda (10-12-2026, desenho C): cartão grande da marca para as áreas dos planos por horas.
CAMPOS_DESTAQUE = ["destaque", "titulo_destaque", "nota_destaque", "ligacao_saldo"]


def _areas(todas: bool = False) -> list:
    if not frappe.db.exists("DocType", "Area de Suporte"):
        return []
    if not frappe.get_meta("Area de Suporte").has_field("destaque"):
        CAMPOS_DESTAQUE.clear()
    f = {} if todas else {"desligado": 0}
    out = []
    for a in frappe.get_all("Area de Suporte", filters=f, fields=["name", "descricao", "icone", "ordem", "desligado"] + CAMPOS_DESTAQUE, order_by="ordem asc, name asc"):
        marcas = frappe.get_all("Marca do Contacto", filters={"parent": a.name, "parenttype": "Area de Suporte"}, pluck="marca")
        out.append({"v": a.name, "descricao": a.descricao or "", "icone": a.icone or "", "ordem": a.ordem or 0,
                    "desligado": int(a.desligado or 0), "marcas": marcas,
                    "destaque": int(a.get("destaque") or 0), "titulo_destaque": a.get("titulo_destaque") or "",
                    "nota_destaque": a.get("nota_destaque") or "", "ligacao_saldo": int(a.get("ligacao_saldo") or 0)})
    return out


@frappe.whitelist(methods=["POST"])
def gravar_area(nome: str, descricao: str = "", icone: str = "", ordem: int = 0, desligado: int = 0, marcas: str = "[]", antigo: str = "",
                destaque: int = None, titulo_destaque: str = None, nota_destaque: str = None, ligacao_saldo: int = None):
    _guarda()
    if "System Manager" not in frappe.get_roles() and "Agent Manager" not in frappe.get_roles():
        frappe.throw("Só quem gere o Desk muda as áreas.", frappe.PermissionError)
    nome = (nome or "").strip()[:140]
    if not nome:
        frappe.throw("Dê um nome à área.")
    antigo = (antigo or "").strip()
    if antigo and antigo != nome and frappe.db.exists("Area de Suporte", antigo):
        frappe.rename_doc("Area de Suporte", antigo, nome, force=True)
    d = frappe.get_doc("Area de Suporte", nome) if frappe.db.exists("Area de Suporte", nome) else frappe.new_doc("Area de Suporte")
    d.nome = nome
    d.descricao = (descricao or "").strip()[:300]
    d.icone = (icone or "").strip()[:40]
    d.ordem = cint(ordem)
    d.desligado = cint(desligado)
    if destaque is not None:
        d.destaque = cint(destaque)
    if titulo_destaque is not None:
        d.titulo_destaque = (titulo_destaque or "").strip()[:140]
    if nota_destaque is not None:
        d.nota_destaque = (nota_destaque or "").strip()[:140]
    if ligacao_saldo is not None:
        d.ligacao_saldo = cint(ligacao_saldo)
    lista = json.loads(marcas) if isinstance(marcas, str) else (marcas or [])
    d.set("marcas", [{"marca": m} for m in lista if frappe.db.exists("Brand", m)])
    d.save(ignore_permissions=True) if not d.is_new() else d.insert(ignore_permissions=True)
    return tipos_pedido()


@frappe.whitelist(methods=["POST"])
def apagar_area(nome: str):
    _guarda()
    if "System Manager" not in frappe.get_roles() and "Agent Manager" not in frappe.get_roles():
        frappe.throw("Só quem gere o Desk muda as áreas.", frappe.PermissionError)
    if frappe.db.exists("Area de Suporte", nome):
        if frappe.get_meta("HD Ticket Type").has_field("orbit_area"):
            frappe.db.sql("update `tabHD Ticket Type` set orbit_area=null where orbit_area=%s", nome)
        frappe.delete_doc("Area de Suporte", nome, ignore_permissions=True)
    return tipos_pedido()


def centro_de_ajuda(marca: str = None) -> dict:
    """As áreas visíveis para a marca, cada uma com os tipos activos dela; os tipos sem área ficam em «outros»."""
    tipos = [t for t in _tipos(False) if t["v"] != "Unspecified"]
    areas = [a for a in _areas(False) if not a["marcas"] or not marca or marca in a["marcas"]]
    ids = {a["v"] for a in areas}
    for a in areas:
        a["tipos"] = [{"v": t["v"], "r": t["r"], "descricao": t["descricao"]} for t in tipos if t["area"] == a["v"]]
    outros = [{"v": t["v"], "r": t["r"], "descricao": t["descricao"]} for t in tipos if t["area"] not in ids and not t["area"]]
    return {"areas": [a for a in areas if a["tipos"]], "outros": outros}


def tipo_por_omissao(doc, method=None):
    """HD Ticket before_insert: o departamento do tipo de pedido, se o ticket ainda não tiver equipa."""
    if doc.get("agent_group") or not doc.get("ticket_type"):
        return
    if frappe.get_meta("HD Ticket Type").has_field("orbit_equipa"):
        eq = frappe.db.get_value("HD Ticket Type", doc.ticket_type, "orbit_equipa")
        if eq:
            doc.agent_group = eq
