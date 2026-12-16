"""Quem trata o suporte de cada cliente (16-12-2026, docs/PLANO-DADOS-CLIENTE-UNIFICADOS.md, S1–S3/D6).

Até aqui os pedidos do Desk iam sempre pela regra de rotação da equipa (Round Robin): não havia
maneira de dizer «os pedidos deste cliente são da Margot». Agora cada Cliente do Desk (HD Customer)
pode ter:

- **Modo** «Rotativo» (por omissão — como antes) ou «Fixo»;
- no fixo, um **Responsável** e um **Substituto** (agentes do Desk). Quando o responsável está
  ausente (ausência aprovada no RH do Orbit para hoje, ou agente desactivado) o pedido vai para o
  substituto; sem nenhum dos dois disponível, cai na rotação da equipa;
- uma **Equipa** do Desk (S1), usada só quando o pedido não traz já a equipa pelo tipo de pedido.

A atribuição fixa faz-se no `after_insert` do ticket, antes da regra de rotação do Frappe (que corre
no `on_update` e não reatribui um ticket que já tem responsável).
"""
from __future__ import annotations

import frappe
from frappe.utils import getdate, nowdate

MODOS = ("Rotativo", "Fixo")


def garantir():
    """after_migrate: campos do suporte no Cliente do Desk."""
    if not frappe.db.exists("DocType", "HD Customer"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    create_custom_fields({"HD Customer": [
        {"fieldname": "orbit_sec_suporte", "label": "Suporte", "fieldtype": "Section Break", "insert_after": "domain"},
        {"fieldname": "orbit_modo_suporte", "label": "Quem trata os pedidos", "fieldtype": "Select",
         "options": "Rotativo\nFixo", "default": "Rotativo", "insert_after": "orbit_sec_suporte",
         "description": "Rotativo: a regra de rotação da equipa. Fixo: o responsável, ou o substituto quando ele está ausente."},
        {"fieldname": "orbit_equipa_suporte", "label": "Equipa", "fieldtype": "Link", "options": "HD Team",
         "insert_after": "orbit_modo_suporte"},
        {"fieldname": "orbit_col_suporte", "fieldtype": "Column Break", "insert_after": "orbit_equipa_suporte"},
        {"fieldname": "orbit_agente_suporte", "label": "Responsável", "fieldtype": "Link", "options": "HD Agent",
         "insert_after": "orbit_col_suporte", "depends_on": "eval:doc.orbit_modo_suporte=='Fixo'"},
        {"fieldname": "orbit_agente_substituto", "label": "Substituto", "fieldtype": "Link", "options": "HD Agent",
         "insert_after": "orbit_agente_suporte", "depends_on": "eval:doc.orbit_modo_suporte=='Fixo'"},
    ]}, update=True)


# ── Disponibilidade ─────────────────────────────────────────────────────────

def ausente(agente: str, dia=None) -> bool:
    """Agente desactivado, ou com uma ausência aprovada no RH que cobre o dia."""
    if not agente or not frappe.db.exists("HD Agent", agente):
        return True
    if not frappe.db.get_value("HD Agent", agente, "is_active"):
        return True
    if not frappe.db.exists("DocType", "Leave Application"):
        return False
    user = frappe.db.get_value("HD Agent", agente, "user") or agente
    empregados = frappe.get_all("Employee", filters={"user_id": user}, pluck="name")
    if not empregados:
        return False
    dia = getdate(dia or nowdate())
    return bool(frappe.db.exists("Leave Application", {
        "employee": ["in", empregados], "docstatus": 1, "status": "Approved",
        "from_date": ["<=", dia], "to_date": [">=", dia]}))


def agente_para(cliente: str | None, dia=None) -> tuple[str | None, str]:
    """(agente, porquê) para um pedido deste cliente; (None, porquê) = fica a rotação."""
    if not cliente or not frappe.get_meta("HD Customer").has_field("orbit_modo_suporte"):
        return None, "sem cliente"
    c = frappe.db.get_value("HD Customer", cliente, ["orbit_modo_suporte", "orbit_agente_suporte",
                                                     "orbit_agente_substituto"], as_dict=True)
    if not c or c.orbit_modo_suporte != "Fixo":
        return None, "rotativo"
    if c.orbit_agente_suporte and not ausente(c.orbit_agente_suporte, dia):
        return c.orbit_agente_suporte, "responsável"
    if c.orbit_agente_substituto and not ausente(c.orbit_agente_substituto, dia):
        return c.orbit_agente_substituto, "substituto (responsável ausente)"
    return None, "responsável e substituto ausentes"


# ── Ganchos do HD Ticket ─────────────────────────────────────────────────────

def equipa(doc, method=None):
    """before_insert (depois de `desk_clientes.preencher`): a equipa do cliente quando o pedido não traz nenhuma."""
    if doc.get("agent_group") or not doc.get("customer"):
        return
    if not frappe.get_meta("HD Customer").has_field("orbit_equipa_suporte"):
        return
    eq = frappe.db.get_value("HD Customer", doc.customer, "orbit_equipa_suporte")
    if eq:
        doc.agent_group = eq


def atribuir(doc, method=None):
    """after_insert: cliente em modo Fixo → responsável (ou substituto). A regra de rotação, que corre a seguir
    no on_update, já não mexe num ticket com responsável."""
    try:
        agente, porque = agente_para(doc.get("customer"))
        if not agente:
            return
        user = frappe.db.get_value("HD Agent", agente, "user") or agente
        from frappe.desk.form import assign_to
        args = {"assign_to": [user], "doctype": "HD Ticket", "name": doc.name,
                "description": f"Suporte fixo do cliente ({porque})"}
        # Frappe 16: só o `_add` aceita ignore_permissions (o pedido pode nascer de um email, sem sessão de agente)
        # A rotação da equipa pode já ter atribuído o pedido a outra pessoa (o Helpdesk corre-a antes deste
        # gancho): no modo fixo essa atribuição automática sai.
        for t in frappe.get_all("ToDo", filters={"reference_type": "HD Ticket", "reference_name": doc.name,
                                                  "status": "Open", "allocated_to": ["!=", user]},
                                fields=["name", "allocated_to"]):
            frappe.db.set_value("ToDo", t.name, "status", "Cancelled")
        if not frappe.db.exists("ToDo", {"reference_type": "HD Ticket", "reference_name": doc.name,
                                          "status": "Open", "allocated_to": user}):
            if hasattr(assign_to, "_add"):
                assign_to._add(args, ignore_permissions=True)
            else:
                assign_to.add(args)
        frappe.db.set_value("HD Ticket", doc.name, "_assign", frappe.as_json([user]), update_modified=False)
        doc._assign = frappe.as_json([user])
    except Exception:  # noqa: BLE001 — nunca impedir a criação do pedido
        frappe.log_error(title=f"Orbit: suporte fixo do ticket {doc.name}")


# ── Ponte com o portal ──────────────────────────────────────────────────────

def da_conta(id_conta: str) -> dict:
    cliente = frappe.db.get_value("HD Customer", {"crm_account_id": str(id_conta)}) \
        if frappe.get_meta("HD Customer").has_field("crm_account_id") else None
    agentes = [{"id": a.name, "nome": a.agent_name or a.name, "ativo": bool(a.is_active), "ausente_hoje": ausente(a.name)}
               for a in frappe.get_all("HD Agent", fields=["name", "agent_name", "is_active"], order_by="agent_name")]
    equipas = frappe.get_all("HD Team", pluck="name", order_by="name")
    d = {"cliente": cliente, "agentes": agentes, "equipas": equipas, "modo": "Rotativo",
         "responsavel": None, "substituto": None, "equipa": None, "hoje": None}
    if cliente:
        c = frappe.db.get_value("HD Customer", cliente, ["orbit_modo_suporte", "orbit_agente_suporte",
                                                          "orbit_agente_substituto", "orbit_equipa_suporte"], as_dict=True)
        d.update({"modo": c.orbit_modo_suporte or "Rotativo", "responsavel": c.orbit_agente_suporte,
                  "substituto": c.orbit_agente_substituto, "equipa": c.orbit_equipa_suporte})
        agente, porque = agente_para(cliente)
        d["hoje"] = {"agente": agente, "porque": porque}
    return d


def definir(id_conta: str, modo: str, responsavel: str | None, substituto: str | None, equipa: str | None,
            nome: str | None = None) -> dict:
    if modo not in MODOS:
        frappe.throw("Modo inválido")
    for a in (responsavel, substituto):
        if a and not frappe.db.exists("HD Agent", a):
            frappe.throw(f"O agente {a} não existe no Desk")
    if equipa and not frappe.db.exists("HD Team", equipa):
        frappe.throw(f"A equipa {equipa} não existe no Desk")
    if modo == "Fixo" and not responsavel:
        frappe.throw("No modo fixo escolha o responsável")
    if responsavel and substituto and responsavel == substituto:
        frappe.throw("O substituto tem de ser outra pessoa")
    cliente = frappe.db.get_value("HD Customer", {"crm_account_id": str(id_conta)})
    if not cliente:
        from orbit.desk_clientes import _hd_por_crm
        org = frappe.db.get_value("CRM Organization", {"crm_account_id": str(id_conta)}) \
            if frappe.db.exists("DocType", "CRM Organization") else None
        cliente = _hd_por_crm(str(id_conta), nome or org)
        if not cliente:
            frappe.throw("Esta conta ainda não tem cliente no Desk")
    frappe.db.set_value("HD Customer", cliente, {
        "orbit_modo_suporte": modo, "orbit_agente_suporte": responsavel or None,
        "orbit_agente_substituto": substituto or None, "orbit_equipa_suporte": equipa or None})
    return da_conta(id_conta)
