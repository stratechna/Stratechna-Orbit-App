"""Responsável por omissão nas leads e negócios novos (09-12-2026; docs/PLANO-FLUXOS-INFORMACAO-ORBIT.md, F1).

Achado A1 do levantamento de 08-12: as leads das caixas de equipa, do portal, do Booking e do WhatsApp sem configuração
nasciam sem responsável. O fluxo «Lead nova — contactar em 24 h» só apanhava as que vieram ter connosco, por isso uma
lead da caixa de correio podia ficar sem dono e sem aviso.

Regra (aceite pelo Vítor a 09-12): toda a lead e todo o negócio que nascem sem responsável ficam com o responsável da
marca («Responsável pelas leads novas», na ficha da Marca). Sem marca, ou com a marca sem responsável, ficam com o
gestor comercial do tenant (`orbit_fluxos_gestor`, o mesmo dos fluxos). O dono é escrito ANTES de gravar, por isso o
próprio CRM atribui (ToDo), avisa no sino e por email e partilha a ficha — nada de aviso nosso por cima.

A marca de uma lead que chega por email só se conhece depois (marcas.de_email corre no email, a seguir à lead). Por
isso, quando a marca é escrita (interface/marcas._por_um → marca_chegou) e também num trabalho logo a seguir a gravar,
a lead volta a ser vista: se ganhou uma marca com outro responsável e ninguém mexeu no dono, passa para esse.

`orbit_responsavel_auto = 1` marca o dono escolhido aqui: o fluxo «Lead contactada por email — responsável» pode
substituí-lo por quem escreveu primeiro (fluxos_crm.py). Um dono escolhido por uma pessoa nunca é tocado.
"""
from __future__ import annotations

import frappe

CAMPO_MARCA = "orbit_responsavel_leads"
CAMPO_AUTO = "orbit_responsavel_auto"
DONO = {"CRM Lead": "lead_owner", "CRM Deal": "deal_owner"}


def garantir():
    """after_migrate: o campo na Marca e a marca de «escolhido automaticamente» nas leads e negócios."""
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
        campos = {"Brand": [{"fieldname": CAMPO_MARCA, "fieldtype": "Link", "options": "User",
                             "label": "Responsável pelas leads novas", "insert_after": "orbit_email_envio",
                             "description": "Quem fica com as leads e os negócios desta marca que chegam sem responsável. "
                                            "Vazio: o gestor comercial do Orbit."}]}
        # 15-12-2026: a caixa de onde o Desk responde aos tickets da marca (orbit/interface/desk.conta_do_ticket)
        campos["Brand"].append({"fieldname": "orbit_email_desk", "fieldtype": "Data", "options": "Email",
                                "label": "Responder aos tickets a partir de", "insert_after": CAMPO_MARCA,
                                "description": "Caixa do Orbit (com envio) de onde saem as respostas do Desk aos tickets desta marca. "
                                               "Vazio: a caixa por onde o ticket entrou, senão a das propostas."})
        for dt in DONO:
            if frappe.db.exists("DocType", dt):
                campos[dt] = [{"fieldname": CAMPO_AUTO, "fieldtype": "Check", "label": "Responsável escolhido automaticamente",
                               "hidden": 1, "read_only": 1, "no_copy": 1, "default": "0"}]
        if not frappe.get_meta("Brand").has_field("orbit_email_envio"):
            campos["Brand"][0].pop("insert_after")
        create_custom_fields(campos, update=True)
        frappe.db.commit()
    except Exception:  # noqa: BLE001 — nunca deita abaixo uma migração
        frappe.db.rollback()
        frappe.log_error(title="orbit responsavel: garantir")


def _activo(u: str | None) -> str | None:
    if u and u not in ("Administrator", "Guest") and frappe.db.get_value("User", u, "enabled"):
        return u
    return None


def responsavel_para(marca: str | None) -> str | None:
    if marca and frappe.get_meta("Brand").has_field(CAMPO_MARCA):
        u = _activo(frappe.db.get_value("Brand", marca, CAMPO_MARCA))
        if u:
            return u
    from orbit.fluxos_crm import gestor
    return _activo(gestor())


def antes_de_inserir(doc, method=None):
    """before_insert de CRM Lead / CRM Deal."""
    campo = DONO.get(doc.doctype)
    if not campo or doc.get(campo) or doc.flags.get("orbit_sem_responsavel") or frappe.flags.in_import \
            or frappe.flags.in_migrate or not doc.meta.has_field(CAMPO_AUTO):
        return
    u = responsavel_para(doc.get("marca"))
    if u:
        doc.set(campo, u)
        doc.set(CAMPO_AUTO, 1)
        doc.flags.orbit_sem_marca_ao_nascer = not doc.get("marca")


def depois_de_inserir(doc, method=None):
    """after_insert: sem marca ao nascer → rever depois de a marca chegar (email, empresa, lead)."""
    if doc.flags.get("orbit_sem_marca_ao_nascer"):
        frappe.enqueue("orbit.responsavel.rever", queue="short", enqueue_after_commit=True,
                       doctype=doc.doctype, nome=doc.name, dono_inicial=doc.get(DONO[doc.doctype]))


def marca_chegou(doctype: str, nome: str):
    """A marca foi escrita depois de o registo nascer (interface/marcas._por_um): rever o dono automático."""
    campo = DONO.get(doctype)
    if not campo or not frappe.get_meta(doctype).has_field(CAMPO_AUTO):
        return
    v = frappe.db.get_value(doctype, nome, [campo, CAMPO_AUTO], as_dict=True)
    if v and v.get(CAMPO_AUTO) and v.get(campo):
        frappe.enqueue("orbit.responsavel.rever", queue="short", enqueue_after_commit=True,
                       doctype=doctype, nome=nome, dono_inicial=v.get(campo))


def rever(doctype: str, nome: str, dono_inicial: str | None):
    campo = DONO.get(doctype)
    if not campo or not frappe.db.exists(doctype, nome):
        return
    v = frappe.db.get_value(doctype, nome, [campo, CAMPO_AUTO, "marca"], as_dict=True)
    if not v or not v.get(CAMPO_AUTO) or v.get(campo) != dono_inicial or not v.get("marca"):
        return
    novo = responsavel_para(v.marca)
    if not novo or novo == dono_inicial:
        return
    # 1.º a atribuição antiga sai — o CRM (crm.api.todo.clear_owner_on_unassign) esvazia o dono ao cancelar um ToDo,
    # por isso o novo dono só se escreve depois
    for t in frappe.get_all("ToDo", filters={"reference_type": doctype, "reference_name": nome,
                                             "allocated_to": dono_inicial, "status": "Open"}, pluck="name"):
        td = frappe.get_doc("ToDo", t)
        td.status = "Cancelled"
        td.save(ignore_permissions=True)
    doc = frappe.get_doc(doctype, nome)
    doc.set(campo, novo)
    doc.set(CAMPO_AUTO, 1)
    doc.flags.ignore_permissions = True
    doc.save(ignore_permissions=True)          # o CRM atribui e avisa o novo responsável
    frappe.db.commit()
