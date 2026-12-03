"""Quem vê as campanhas «Em preparação» (F1c do editor de newsletters, 03-12-2026;
docs/PLANO-EDITOR-NEWSLETTERS-ARRASTAR.md §12).

Uma proposta da IA do portal nasce no Orbit do cliente em «Em preparação», para a Stratechna a paginar no editor.
Até o portal a entregar aprovada, o cliente não a vê: nem nas listas, nem na pesquisa, nem a abrir pelo endereço.
Vê-a quem é da Stratechna — o Administrator e as contas @stratechna.pt / @stratechna.com (é assim que se entra em
assistência no Orbit de um cliente).
"""

import frappe

ESTADO = "Em preparação"
DOMINIOS_DA_CASA = ("@stratechna.pt", "@stratechna.com")


def da_casa(user: str | None = None) -> bool:
    user = (user or frappe.session.user or "").lower()
    return user == "administrator" or user.endswith(DOMINIOS_DA_CASA)


def condicao(user: str | None = None) -> str:
    if da_casa(user):
        return ""
    return "(`tabCampanha de Marketing`.`estado` != {0})".format(frappe.db.escape(ESTADO))


def pode(doc, ptype=None, user=None) -> bool:
    estado = doc.get("estado") if hasattr(doc, "get") else getattr(doc, "estado", None)
    if estado == ESTADO and not da_casa(user):
        return False
    # True e não None: o Frappe trata qualquer valor falso como recusa (ver orbit/emails_crm.py::pode).
    return True
