"""Alterações feitas no CRM da casa voltam ao portal (16-12-2026, docs/PLANO-DADOS-CLIENTE-UNIFICADOS.md, U4/D3).

O portal da Stratechna usa como CRM o Orbit da casa (inquilino «stratechna»). Até aqui só o portal escrevia
no CRM: um nome, cargo, telefone ou email mudado directamente no Orbit ficava com a cópia antiga no portal
(`conta_contactos`) e nas caches da entidade legal das marcas. Agora, quando uma pessoa (Contact), uma empresa
(CRM Organization) ou a morada de uma empresa (Address) muda no Orbit por alguém que não é o portal, o Orbit
avisa o portal, assinado (`POST /api/v1/orbit/ficha-alterada`), e o portal relê a conta.

- Só no Orbit da casa: nos outros inquilinos os contactos não são clientes do portal.
- O que o próprio portal escreve (utilizador de integração) não volta — sem ciclos.
- Corre em fila depois do commit; uma falha só fica registada (a conferência nocturna do portal apanha-a).
"""
from __future__ import annotations

import hashlib
import hmac
import json

import frappe

CAMPOS_CONTACTO = ("first_name", "last_name", "designation", "email_id", "phone", "mobile_no", "company_name",
                   "aprova_redes_sociais", "aprova_publicidade_digital")
CAMPOS_EMPRESA = ("organization_name", "nipc", "telefone", "website", "email_contabilidade", "address")
CAMPOS_MORADA = ("address_line1", "address_line2", "city", "pincode", "state", "country")


def _activo() -> bool:
    conf = frappe.conf
    return conf.get("orbit_inquilino") == "stratechna" and bool(conf.get("orbit_portal_segredo"))


def _do_portal() -> bool:
    from orbit.portal import PORTAL_UTILIZADORES
    return frappe.session.user in PORTAL_UTILIZADORES or bool(frappe.flags.get("orbit_sem_portal"))


def _mudou(doc, campos) -> list:
    if doc.is_new() or not doc.get_doc_before_save():
        return list(campos)
    return [c for c in campos if doc.has_value_changed(c)]


def _contas_do_contacto(doc) -> list:
    orgs = {l.link_name for l in doc.links or [] if l.link_doctype == "CRM Organization"}
    if doc.get("company_name"):
        orgs.add(doc.company_name)
    antes = doc.get_doc_before_save()
    if antes:   # a pessoa mudou de empresa: a conta antiga também se relê
        orgs |= {l.link_name for l in antes.links or [] if l.link_doctype == "CRM Organization"}
        if antes.get("company_name"):
            orgs.add(antes.company_name)
    return sorted({frappe.db.get_value("CRM Organization", o, "crm_account_id") or o
                   for o in orgs if o and frappe.db.exists("CRM Organization", o)})


def _pedir(tipo: str, ident: str, contas: list, campos: list) -> None:
    frappe.enqueue("orbit.ficha_portal.enviar", queue="short", enqueue_after_commit=True,
                   job_id=f"ficha-portal:{tipo}:{ident}", deduplicate=True,
                   tipo=tipo, ident=ident, contas=contas, campos=campos, quem=frappe.session.user)


# ── Ganchos ──────────────────────────────────────────────────────────────────

def contacto_gravado(doc, method=None):
    try:
        if not _activo() or _do_portal():
            return
        campos = _mudou(doc, CAMPOS_CONTACTO)
        if not campos:
            return
        contas = _contas_do_contacto(doc)
        if contas:
            _pedir("contacto", doc.get("zoho_id") or doc.name, contas, campos)
    except Exception:  # noqa: BLE001 — nunca impedir a gravação
        frappe.log_error(title=f"Orbit: aviso ao portal do contacto {doc.name}")


def contacto_apagado(doc, method=None):
    try:
        if _activo() and not _do_portal():
            contas = _contas_do_contacto(doc)
            if contas:
                _pedir("contacto", doc.get("zoho_id") or doc.name, contas, ["apagado"])
    except Exception:  # noqa: BLE001
        frappe.log_error(title=f"Orbit: aviso ao portal do contacto apagado {doc.name}")


def empresa_gravada(doc, method=None):
    try:
        if not _activo() or _do_portal():
            return
        campos = _mudou(doc, CAMPOS_EMPRESA)
        if campos:
            conta = doc.get("crm_account_id") or doc.name
            _pedir("empresa", conta, [conta], campos)
    except Exception:  # noqa: BLE001
        frappe.log_error(title=f"Orbit: aviso ao portal da empresa {doc.name}")


def morada_gravada(doc, method=None):
    """A morada de faturação da empresa é um Address à parte: mudá-la também é mudar a ficha."""
    try:
        if not _activo() or _do_portal() or not _mudou(doc, CAMPOS_MORADA):
            return
        orgs = {l.link_name for l in doc.links or [] if l.link_doctype == "CRM Organization"}
        orgs |= set(frappe.get_all("CRM Organization", filters={"address": doc.name}, pluck="name"))
        for o in orgs:
            conta = frappe.db.get_value("CRM Organization", o, "crm_account_id") or o
            _pedir("empresa", conta, [conta], ["morada"])
    except Exception:  # noqa: BLE001
        frappe.log_error(title=f"Orbit: aviso ao portal da morada {doc.name}")


# ── Envio ────────────────────────────────────────────────────────────────────

def enviar(tipo: str, ident: str, contas: list, campos: list, quem: str | None = None) -> None:
    import requests
    conf = frappe.conf
    seg = conf.get("orbit_portal_segredo")
    if not seg:
        return
    base = (conf.get("orbit_portal_url") or "https://portal.stratechna.com").rstrip("/")
    corpo = json.dumps({"tenant": conf.get("orbit_inquilino"), "tipo": tipo, "id": ident, "contas": contas,
                        "campos": campos, "quem": quem}, ensure_ascii=False).encode()
    try:
        r = requests.post(f"{base}/api/v1/orbit/ficha-alterada", data=corpo, timeout=30,
                          headers={"Content-Type": "application/json",
                                   "X-Orbit-Assinatura": hmac.new(seg.encode(), corpo, hashlib.sha256).hexdigest()})
        if r.status_code >= 300:
            frappe.logger("orbit").warning(f"ficha alterada ao portal ({tipo} {ident}): HTTP {r.status_code} {r.text[:200]}")
    except Exception as e:  # noqa: BLE001
        frappe.logger("orbit").warning(f"ficha alterada ao portal ({tipo} {ident}): {e}")
