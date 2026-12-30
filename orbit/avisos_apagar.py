"""Os avisos de um registo saem com ele (30-12-2026, pedido do Vítor: uma lead sem interesse não se deixava apagar).

O CRM cria um «CRM Notification» em cada atribuição, menção ou tarefa, com ligação ao registo; o Frappe recusa
depois apagar esse registo por «estar ligado à notificação». Um aviso não é motivo para guardar o registo, e sem ele
não leva a lado nenhum: apaga-se no `on_trash`, antes de o Frappe procurar as ligações. Os do sino (Notification Log)
não impedem nada, mas ficavam a apontar para um registo que já não existe.

O mesmo com o histórico dos fluxos automáticos («Automation Run»), que todas as leads têm desde a pontuação automática:
sai com o registo, e uma execução à espera deixa de correr. O que tem conteúdo (WhatsApp, documentos) continua a impedir.
"""
from __future__ import annotations

import frappe

LIGACOES = (("CRM Notification", "reference_doctype", "reference_name"),
            ("CRM Notification", "notification_type_doctype", "notification_type_doc"),
            ("Notification Log", "document_type", "document_name"))


def ao_apagar(doc, method=None):
    for dt, tipo, nome in LIGACOES:
        if frappe.db.exists("DocType", dt):
            frappe.db.delete(dt, {tipo: doc.doctype, nome: str(doc.name)})
    if frappe.db.exists("DocType", "Automation Run"):
        for n in frappe.get_all("Automation Run", filters={"reference_doctype": doc.doctype, "reference_name": str(doc.name)}, pluck="name"):
            if frappe.db.exists("DocType", "Automation Event Subscription"):
                frappe.db.delete("Automation Event Subscription", {"run": n})
            frappe.delete_doc("Automation Run", n, ignore_permissions=True, force=True, delete_permanently=True)
