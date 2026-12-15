"""Cronómetro único do Orbit (07-12-2026, Z3 de docs/PLANO-DESK-TICKETS.md §4).

Um cronómetro é um registo «Orbit Cronometro» no servidor, preso a um ticket do Desk (HD Ticket), a um projeto ou a
uma tarefa. Por isso sobrevive a fechar o browser e é o MESMO no Desk do /orbit, na barra de topo de todas as apps e no
Stratechna Timer (que chega pelo portal, `ponte`). Só um corre de cada vez por pessoa: iniciar outro põe os restantes em
pausa (como no Zoho Desk).

Ao parar, a pessoa confirma as horas (o tempo medido ao minuto, desde 15-12-2026), a descrição e se é faturável; nasce uma
linha da Folha de horas pelo mesmo `orbit.interface.tempo.registar` do resto do Orbit, e a folha segue para o livro de
horas do cliente no portal (`orbit.portal.tempo_submetido`). Sem ticket nem projeto não há cronómetro; um ticket sem
cliente não regista (o tempo não teria a quem contar).

O cronómetro mede trabalho humano. A regra «estimativa, não cronómetro» vale só para o trabalho automático da casa.
"""
from __future__ import annotations

import frappe
from frappe.utils import cint, flt, get_datetime, getdate, now_datetime, time_diff_in_seconds

DT = "Orbit Cronometro"
ALVOS = ("HD Ticket", "Project", "Task")


def _guarda():
    if frappe.session.user == "Guest":
        frappe.throw("Entre no Orbit.", frappe.PermissionError)
    if not frappe.db.exists("DocType", DT):
        frappe.throw("O cronómetro ainda não está instalado neste Orbit.")


def segundos(c) -> int:
    fim = get_datetime(c.pausado_em) if c.pausado_em else now_datetime()
    return max(int(time_diff_in_seconds(fim, get_datetime(c.inicio))) - cint(c.segundos_pausa), 0)


def horas_sugeridas(seg: int) -> float:
    """15-12-2026: o tempo medido ao minuto (antes ao quarto de hora), nunca menos de um minuto."""
    return round(max(1, round(seg / 60)) / 60, 4)


def titulo(dt: str, nm: str) -> str:
    if dt == "HD Ticket":
        return f"#{nm} " + (frappe.db.get_value(dt, nm, "subject") or "")
    if dt == "Project":
        return frappe.db.get_value(dt, nm, "project_name") or nm
    if dt == "Task":
        return frappe.db.get_value(dt, nm, "subject") or nm
    return nm


def cliente(dt: str, nm: str) -> str | None:
    """O cliente a quem o tempo conta (nome para mostrar); None se não houver."""
    if dt == "HD Ticket":
        from orbit.desk_clientes import cliente_do_ticket_gravado
        return cliente_do_ticket_gravado(nm)
    if dt == "Task":
        nm = frappe.db.get_value("Task", nm, "project")
        dt = "Project" if nm else dt
    if dt == "Project" and nm:
        return frappe.db.get_value("Project", nm, "customer")
    return None


def _lista(user: str) -> list:
    out = []
    for c in frappe.get_all(DT, filters={"utilizador": user}, order_by="modified desc",
                            fields=["name", "ref_doctype", "ref_name", "titulo", "inicio", "pausado_em", "segundos_pausa", "descricao"]):
        s = segundos(c)
        out.append({"nome": c.name, "ref_doctype": c.ref_doctype, "ref_name": c.ref_name, "titulo": c.titulo,
                    "cliente": cliente(c.ref_doctype, c.ref_name), "segundos": s, "a_correr": not c.pausado_em,
                    "descricao": c.descricao or "", "inicio": c.inicio, "horas_sugeridas": horas_sugeridas(s),
                    "ligacao": f"/orbit?app=desk#/ticket/{c.ref_name}" if c.ref_doctype == "HD Ticket" else None})
    out.sort(key=lambda x: (not x["a_correr"],))
    return out


@frappe.whitelist()
def estado():
    _guarda()
    return {"cronometros": _lista(frappe.session.user), "agora": now_datetime()}


def _meu(nome: str):
    c = frappe.get_doc(DT, nome)
    if c.utilizador != frappe.session.user:
        frappe.throw("Este cronómetro não é seu.", frappe.PermissionError)
    return c


def _pausar_outros(user: str, excepto: str | None = None):
    for n in frappe.get_all(DT, filters={"utilizador": user, "pausado_em": ["is", "not set"]}, pluck="name"):
        if n != excepto:
            frappe.db.set_value(DT, n, "pausado_em", now_datetime())


def _retomar(c):
    if c.pausado_em:
        c.segundos_pausa = cint(c.segundos_pausa) + int(time_diff_in_seconds(now_datetime(), get_datetime(c.pausado_em)))
        c.pausado_em = None
        c.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def iniciar(ref_name: str, ref_doctype: str = "HD Ticket", descricao: str = ""):
    """Começa (ou retoma) o cronómetro deste registo e põe os outros da pessoa em pausa."""
    _guarda()
    if ref_doctype not in ALVOS or not frappe.db.exists(ref_doctype, ref_name):
        frappe.throw("O cronómetro conta sempre num ticket, num projeto ou numa tarefa.")
    frappe.get_doc(ref_doctype, ref_name).check_permission("read")
    u = frappe.session.user
    ja = frappe.db.get_value(DT, {"utilizador": u, "ref_doctype": ref_doctype, "ref_name": ref_name})
    _pausar_outros(u, ja)
    if ja:
        _retomar(frappe.get_doc(DT, ja))
    else:
        frappe.get_doc({"doctype": DT, "utilizador": u, "ref_doctype": ref_doctype, "ref_name": ref_name,
                        "titulo": titulo(ref_doctype, ref_name)[:200], "inicio": now_datetime(), "segundos_pausa": 0,
                        "descricao": (descricao or "")[:1000]}).insert(ignore_permissions=True)
    return estado()


@frappe.whitelist(methods=["POST"])
def pausar(nome: str):
    _guarda()
    c = _meu(nome)
    if not c.pausado_em:
        c.pausado_em = now_datetime()
        c.save(ignore_permissions=True)
    return estado()


@frappe.whitelist(methods=["POST"])
def retomar(nome: str):
    _guarda()
    c = _meu(nome)
    _pausar_outros(c.utilizador, c.name)
    _retomar(c)
    return estado()


@frappe.whitelist(methods=["POST"])
def descartar(nome: str):
    _guarda()
    _meu(nome).delete(ignore_permissions=True)
    return estado()


@frappe.whitelist(methods=["POST"])
def parar(nome: str, horas: float = None, descricao: str = "", faturavel: int = 1):
    """Pára e regista: uma linha da Folha de horas no dia em que o cronómetro começou."""
    _guarda()
    c = _meu(nome)
    h = flt(horas) or horas_sugeridas(segundos(c))
    descricao = (descricao or c.descricao or "").strip()
    if not descricao:
        frappe.throw("Descreva o que foi feito.")
    from orbit.interface.tempo import registar
    args = {"data": str(getdate(c.inicio)), "horas": h, "descricao": descricao, "faturavel": cint(faturavel), "inicio": str(c.inicio)}
    if c.ref_doctype == "HD Ticket":
        from orbit.desk_clientes import exigir_cliente
        exigir_cliente(c.ref_name)
        args["ticket"] = c.ref_name
    elif c.ref_doctype == "Project":
        args["projeto"] = c.ref_name
    else:
        args["tarefa"] = c.ref_name
        args["projeto"] = frappe.db.get_value("Task", c.ref_name, "project")
    r = registar(**args)
    c.delete(ignore_permissions=True)
    out = estado()
    out["timesheet"] = r.get("timesheet")
    return out


# ── Ponte para o Stratechna Timer (chega pelo portal, que confirma a entrada da pessoa) ───────────────────────────
@frappe.whitelist(methods=["POST"])
def ponte(dados):
    """O portal fala em nome de uma pessoa da equipa: {"utilizador", "accao", ...args}."""
    from orbit.portal import _dados, _so_portal
    _so_portal()
    d = _dados(dados) or {}
    u = (d.pop("utilizador", "") or "").strip().lower()
    accao = d.pop("accao", "estado")
    if not u or not frappe.db.exists("User", u) or not frappe.db.get_value("User", u, "enabled"):
        frappe.throw("Esta pessoa não tem conta neste Orbit.")
    funcoes = {"estado": estado, "iniciar": iniciar, "pausar": pausar, "retomar": retomar, "parar": parar,
               "descartar": descartar, "meus_tickets": meus_tickets}
    if accao not in funcoes:
        frappe.throw("Acção desconhecida.")
    antes = frappe.session.user
    frappe.set_user(u)
    try:
        return funcoes[accao](**d)
    finally:
        frappe.set_user(antes)


@frappe.whitelist()
def meus_tickets():
    """Os tickets abertos atribuídos à pessoa (para começar um cronómetro sem abrir o Desk)."""
    _guarda()
    if not frappe.db.exists("DocType", "HD Ticket"):
        return []
    from orbit.interface.desk import _resolvidos
    u = frappe.session.user
    linhas = frappe.get_list("HD Ticket", filters=[["status", "not in", _resolvidos()], ["_assign", "like", f'%"{u}"%']],
                             fields=["name", "subject", "customer", "raised_by", "priority"], order_by="modified desc", limit=30)
    return [{"nome": t.name, "assunto": t.subject, "cliente": t.customer or t.raised_by, "prioridade": t.priority} for t in linhas]
