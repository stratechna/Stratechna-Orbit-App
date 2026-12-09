"""O cliente de cada ticket do Desk (07-12-2026, docs/PLANO-DESK-TICKETS.md §4).

Achado de 07-12: dos 163 tickets abertos na Stratechna desde 10-10 nenhum tinha cliente (`customer` do HD Ticket nem
`crm_account_id`). O tempo registado nesses tickets ia para a Folha de horas mas o portal deitava-o fora — sem cliente
não há livro de horas onde contar. Aqui o ticket ganha o cliente sozinho, pela ordem:

1. o contacto do ticket (ou o remetente) ligado a um HD Customer, a um Customer do ERPNext ou a uma CRM Organization;
2. o domínio do remetente (o HD Customer com esse `domain`; os correios gratuitos — gmail, sapo… — nunca contam);
3. outro ticket do mesmo domínio que já tenha cliente.

Quando se chega a um cliente do CRM/ERP que ainda não é HD Customer, cria-se o HD Customer com o mesmo `crm_account_id`
(a chave de cliente do portal). Quando alguém escolhe o cliente à mão, o domínio do remetente fica aprendido.
"""
from __future__ import annotations

import frappe

GRATUITOS = {"gmail.com", "googlemail.com", "hotmail.com", "hotmail.pt", "outlook.com", "outlook.pt", "live.com", "live.com.pt",
             "msn.com", "yahoo.com", "yahoo.com.br", "yahoo.es", "icloud.com", "me.com", "mac.com", "sapo.pt", "mail.pt",
             "netcabo.pt", "clix.pt", "iol.pt", "gmx.com", "gmx.net", "proton.me", "protonmail.com", "aol.com"}


def _dominio(email: str | None) -> str:
    e = (email or "").strip().lower()
    return e.rsplit("@", 1)[-1].strip(" >") if "@" in e else ""


def _interno(dominio: str) -> bool:
    """Domínios da própria empresa do Orbit (os das contas de correio da casa) não são clientes."""
    if not dominio:
        return True
    casa = frappe.cache().get_value("orbit_desk_dominios_casa")
    if casa is None:
        casa = sorted({_dominio(e) for e in frappe.get_all("Email Account", pluck="email_id") if e})
        frappe.cache().set_value("orbit_desk_dominios_casa", casa, expires_in_sec=3600)
    return dominio in casa


def _hd_por_crm(crm: str | None, nome: str | None = None) -> str | None:
    if not crm:
        return None
    meta = frappe.get_meta("HD Customer")
    if meta.has_field("crm_account_id"):
        hd = frappe.db.get_value("HD Customer", {"crm_account_id": crm})
        if hd:
            return hd
    if not nome:
        return None
    if frappe.db.exists("HD Customer", nome):
        if meta.has_field("crm_account_id") and not frappe.db.get_value("HD Customer", nome, "crm_account_id"):
            frappe.db.set_value("HD Customer", nome, "crm_account_id", crm, update_modified=False)
        return nome
    d = {"doctype": "HD Customer", "customer_name": nome[:140]}
    if meta.has_field("crm_account_id"):
        d["crm_account_id"] = crm
    return frappe.get_doc(d).insert(ignore_permissions=True).name


def _pelo_contacto(contacto: str | None, email: str | None) -> str | None:
    if not contacto and email:
        contacto = frappe.db.get_value("Contact Email", {"email_id": email}, "parent") or frappe.db.get_value("Contact", {"email_id": email})
    if not contacto or not frappe.db.exists("Contact", contacto):
        return None
    for l in frappe.get_all("Dynamic Link", filters={"parenttype": "Contact", "parent": contacto},
                            fields=["link_doctype", "link_name"]):
        if l.link_doctype == "HD Customer":
            return l.link_name
        if l.link_doctype == "Customer" and frappe.get_meta("Customer").has_field("crm_account_id"):
            hd = _hd_por_crm(frappe.db.get_value("Customer", l.link_name, "crm_account_id"), l.link_name)
            if hd:
                return hd
    empresa = frappe.db.get_value("Contact", contacto, "company_name")
    if empresa:
        if frappe.db.exists("HD Customer", empresa):
            return empresa
        if frappe.db.exists("DocType", "CRM Organization") and frappe.get_meta("CRM Organization").has_field("crm_account_id"):
            crm = frappe.db.get_value("CRM Organization", empresa, "crm_account_id")
            hd = _hd_por_crm(crm, empresa)
            if hd:
                return hd
    return None


def descobrir(contacto: str | None, email: str | None, excepto: str | None = None) -> str | None:
    dom = _dominio(email)
    if _interno(dom):
        return None
    hd = _pelo_contacto(contacto, email)
    if hd:
        return hd
    if dom and dom not in GRATUITOS:
        hd = frappe.db.get_value("HD Customer", {"domain": dom})
        if hd:
            return hd
        f = {"raised_by": ["like", f"%@{dom}"], "customer": ["is", "set"]}
        if excepto:
            f["name"] = ["!=", excepto]
        r = frappe.get_all("HD Ticket", filters=f, fields=["customer"], order_by="creation desc", limit=1)
        if r:
            return r[0].customer
    return None


def preencher(doc, method=None):
    """HD Ticket before_insert/validate: sem cliente → procura-o; com cliente escolhido à mão → aprende o domínio."""
    if not doc.get("customer"):
        hd = descobrir(doc.get("contact"), doc.get("raised_by"), None if doc.is_new() else doc.name)
        if hd:
            doc.customer = hd
        return
    antes = None if doc.is_new() else doc.get_doc_before_save()
    if antes and not antes.get("customer"):
        dom = _dominio(doc.get("raised_by"))
        if dom and dom not in GRATUITOS and not _interno(dom) and not frappe.db.get_value("HD Customer", doc.customer, "domain") \
                and not frappe.db.exists("HD Customer", {"domain": dom}):
            frappe.db.set_value("HD Customer", doc.customer, "domain", dom, update_modified=False)


def cliente_do_ticket_gravado(nome: str) -> str | None:
    t = frappe.db.get_value("HD Ticket", nome, ["customer", "crm_account_id"], as_dict=True) if frappe.db.exists("HD Ticket", nome) else None
    if not t:
        return None
    return t.customer or (frappe.db.get_value("Customer", {"crm_account_id": t.crm_account_id}) if t.get("crm_account_id") else None)


def crm_do_ticket(nome: str) -> str | None:
    t = frappe.db.get_value("HD Ticket", nome, ["customer", "crm_account_id"], as_dict=True)
    if not t:
        return None
    if t.get("crm_account_id"):
        return t.crm_account_id
    if t.customer and frappe.get_meta("HD Customer").has_field("crm_account_id"):
        return frappe.db.get_value("HD Customer", t.customer, "crm_account_id")
    return None


def exigir_cliente(nome: str):
    if not cliente_do_ticket_gravado(nome):
        frappe.throw(f"O ticket #{nome} ainda não tem cliente. Escolha o cliente no ticket antes de registar o tempo — "
                     "sem cliente o tempo não conta em nenhum livro de horas.")


def customer_erp(nome: str) -> str | None:
    """O Customer do ERPNext para a Folha de horas (pelo crm_account_id ou pelo ERPNext Customer do HD Customer)."""
    crm = crm_do_ticket(nome)
    if crm and frappe.get_meta("Customer").has_field("crm_account_id"):
        c = frappe.db.get_value("Customer", {"crm_account_id": crm})
        if c:
            return c
    hd = frappe.db.get_value("HD Ticket", nome, "customer")
    if hd:
        erp = frappe.db.get_value("HD Customer", hd, "erpnext_customer") if frappe.get_meta("HD Customer").has_field("erpnext_customer") else None
        if erp and frappe.db.exists("Customer", erp):
            return erp
        if frappe.db.exists("Customer", hd):
            return hd
    return None


def preencher_todos(dias: int = 120) -> dict:
    """Passagem única (e de noite): tickets recentes sem cliente."""
    feitos = 0
    vistos = frappe.get_all("HD Ticket", filters={"customer": ["is", "not set"], "creation": [">", frappe.utils.add_days(frappe.utils.nowdate(), -dias)]},
                            fields=["name", "contact", "raised_by"])
    for t in vistos:
        hd = descobrir(t.contact, t.raised_by, t.name)
        if hd:
            frappe.db.set_value("HD Ticket", t.name, "customer", hd, update_modified=False)
            feitos += 1
    frappe.db.commit()
    return {"vistos": len(vistos), "preenchidos": feitos}


def de_noite():
    """Cron 04:10 (09-12-2026, F9): a passagem de noite sobre os últimos 30 dias; nunca parte o agendador."""
    if not frappe.db.exists("DocType", "HD Ticket"):
        return
    try:
        preencher_todos(dias=30)
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="Orbit: clientes dos tickets (de noite)")
