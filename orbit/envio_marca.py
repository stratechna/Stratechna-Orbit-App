"""A caixa de envio de cada marca (31-12-2026, pedido do Vítor para o Orbit da JF).

«Qualquer email da Arnox deve ser enviado de geral@arnox.pt; da JFusados, de geral@jfusados.com; da Shopinox, de
info@shopinox.eu» — seja qual for o utilizador. A caixa é a da Marca, «Enviar as propostas a partir de»
(`Brand.orbit_email_envio`), e tem de ser uma conta do Orbit com envio ligado.

Só vale nos Orbit com `orbit_envio_por_marca` no site_config; nos outros nada muda (a pessoa escolhe a caixa).

Aplica-se a todo o email escrito por uma pessoa num registo (Communication com envio): os ecrãs do /orbit, os
originais do CRM e do ERP e o Desk passam todos por aqui. Não toca nos emails lidos da pasta Enviados das caixas (já
saíram), nas campanhas (caixa de marketing da marca) nem nos avisos internos do sistema.
"""
from __future__ import annotations

import frappe

CAMPOS = ("orbit_marca", "marca")


def ligado() -> bool:
    return bool(frappe.utils.cint(frappe.conf.get("orbit_envio_por_marca")))


def marca_do_registo(doctype: str | None, name: str | None) -> str | None:
    """A marca do registo; no contacto, só quando tem uma única (com várias não se adivinha)."""
    if not (doctype and name) or not frappe.db.exists(doctype, name):
        return None
    meta = frappe.get_meta(doctype)
    for c in CAMPOS:
        if meta.has_field(c):
            v = frappe.db.get_value(doctype, name, c)
            if v and frappe.db.exists("Brand", v):
                return v
    if doctype == "Contact":
        from orbit.interface.marcas import marcas_do_contacto
        m = marcas_do_contacto(name)
        return m[0] if len(m) == 1 else None
    return None


def _caixa(marca: str | None) -> dict | None:
    email = frappe.db.get_value("Brand", marca, "orbit_email_envio") if marca else None
    if not email:
        return None
    return frappe.db.get_value("Email Account", {"email_id": email, "enable_outgoing": 1},
                               ["name", "email_id"], as_dict=True)


def conta_de_envio(doctype: str | None, name: str | None, email: str | None = None) -> dict | None:
    """A caixa ({name, email_id}) de onde este email tem de sair: a da marca do registo; se o registo não a diz, a da
    marca do domínio da caixa escolhida. None = fica a caixa escolhida."""
    if not ligado():
        return None
    marca = marca_do_registo(doctype, name)
    if not marca and email and "@" in email:
        from orbit.interface.marcas import de_dominio
        marca = de_dominio(email.rsplit("@", 1)[-1])
    return _caixa(marca)


def aplicar(doc, method=None):
    """Communication.before_insert: troca o remetente pela caixa da marca."""
    if not ligado() or doc.get("communication_medium") != "Email" or doc.get("sent_or_received") != "Sent" \
            or doc.get("communication_type") not in ("Communication", None, "") or doc.get("uid") or frappe.flags.orbit_email_lido:
        return
    from email.utils import parseaddr
    c = conta_de_envio(doc.get("reference_doctype"), doc.get("reference_name"), parseaddr(doc.get("sender") or "")[1])
    if not c or (parseaddr(doc.get("sender") or "")[1].lower() == c.email_id.lower() and doc.get("email_account") == c.name):
        return
    doc.sender = c.email_id
    doc.email_account = c.name
