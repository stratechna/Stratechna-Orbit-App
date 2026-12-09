"""O ToDo fecha-se quando o registo fecha (09-12-2026; docs/PLANO-FLUXOS-INFORMACAO-ORBIT.md, F2).

Achado A2 do levantamento de 08-12: 229 ToDo abertos na Stratechna, mais de cem de negócios já ganhos ou perdidos —
a lista «A minha lista» deixava de servir. O CRM e o Desk criam o ToDo ao atribuir, mas nunca o fecham.

Aqui: quando um negócio ou uma lead passa a uma fase de tipo Ganho/Perdido (ou a lead é convertida), uma tarefa do
CRM fica «Done»/«Canceled», uma tarefa de projecto fica «Completed»/«Cancelled» ou um ticket passa a uma fase da
categoria «Resolved», os ToDo abertos desse registo passam a «Closed». Nunca «Cancelled»: o CRM esvaziaria o
responsável (crm.api.todo.clear_owner_on_unassign) e avisaria a pessoa de que perdeu a atribuição. Reabrir o
registo não reabre o ToDo (o CRM volta a atribuir se o dono mudar).
"""
from __future__ import annotations

import frappe


def _fechado(doc) -> bool:
    dt, st = doc.doctype, doc.get("status")
    if dt in ("CRM Deal", "CRM Lead"):
        if dt == "CRM Lead" and doc.get("converted"):
            return True
        return bool(st) and frappe.db.get_value(f"{dt} Status", st, "type") in ("Won", "Lost")
    if dt == "CRM Task":
        return st in ("Done", "Canceled")
    if dt == "Task":
        return st in ("Completed", "Cancelled")
    if dt == "HD Ticket":
        return bool(st) and frappe.db.get_value("HD Ticket Status", st, "category") == "Resolved"
    return False


def ao_gravar(doc, method=None):
    """on_update de CRM Deal, CRM Lead, CRM Task, Task e HD Ticket."""
    try:
        if not (doc.has_value_changed("status") or (doc.doctype == "CRM Lead" and doc.has_value_changed("converted"))):
            return
        if not _fechado(doc):
            return
        fechar(doc.doctype, doc.name)
    except Exception:  # noqa: BLE001 — nunca impede gravar o registo
        frappe.log_error(title=f"Orbit: fechar ToDo de {doc.doctype} {doc.name}")


def fechar(doctype: str, nome: str) -> int:
    n = 0
    for t in frappe.get_all("ToDo", filters={"reference_type": doctype, "reference_name": nome, "status": "Open"}, pluck="name"):
        td = frappe.get_doc("ToDo", t)
        td.status = "Closed"
        td.flags.ignore_permissions = True
        td.save(ignore_permissions=True)   # ToDo.on_update tira a pessoa do _assign do registo
        n += 1
    return n
