"""Definições › Utilizadores: criar e desactivar utilizadores no próprio Orbit, com aviso de licenças (25-11-2026,
docs/PLANO-ORBIT-UTILIZADORES-LICENCAS.md, D1–D6 aceites).

O contratado vive no portal (quantidade da subscrição W15…). Cada acção vai ao portal, assinada com o segredo do tenant
(`orbit_portal_segredo`, HMAC-SHA256 em `X-Orbit-Assinatura`), para `POST /api/v1/orbit/utilizadores`, que usa as mesmas
funções do bloco Pessoas do portal e aplica a pessoa ao tenant (verbo `marcas-tenant`). O Orbit só mostra e pede.
"""
import hashlib
import hmac
import json
from urllib.parse import urlparse

import frappe


def _base():
    url = frappe.conf.get("orbit_portal_url") or (frappe.conf.get("orbit_portal_tempo_url") or "").split("/api/")[0]
    return (url or "").rstrip("/"), frappe.conf.get("orbit_portal_segredo")


def _admin():
    return "System Manager" in frappe.get_roles() or frappe.session.user == "Administrator"


def _pedir(acao: str, **dados):
    if frappe.session.user == "Guest":
        frappe.throw("Sem sessão.", frappe.PermissionError)
    base, seg = _base()
    if not base or not seg:
        return {"disponivel": False, "mensagem": "Este Orbit não está ligado ao portal Stratechna."}
    import requests
    corpo = json.dumps({"acao": acao, "site": frappe.local.site, "host": urlparse(frappe.utils.get_url()).hostname,
                        "quem": frappe.session.user, "admin": _admin(), **dados}, ensure_ascii=False).encode()
    r = requests.post(f"{base}/api/v1/orbit/utilizadores", data=corpo, timeout=120,
                      headers={"Content-Type": "application/json",
                               "X-Orbit-Assinatura": hmac.new(seg.encode(), corpo, hashlib.sha256).hexdigest()})
    if r.status_code >= 300:
        frappe.throw(f"O portal não respondeu ({r.status_code}). Tente daqui a pouco.")
    return r.json()


@frappe.whitelist()
def estado():
    return _pedir("estado")


@frappe.whitelist()
def candidatas():
    return _pedir("candidatas")


@frappe.whitelist(methods=["POST"])
def novo(pessoa, aceito_custo=0):
    if isinstance(pessoa, str):
        pessoa = json.loads(pessoa)
    return _pedir("novo", pessoa=pessoa, aceito_custo=bool(int(aceito_custo or 0)))


@frappe.whitelist(methods=["POST"])
def desactivar(email, reactivar=0):
    return _pedir("desactivar", email=email, reactivar=bool(int(reactivar or 0)))


# ── Quotas do Docs (06-12-2026, docs/PLANO-PRECOS-APPS-ORBIT.md §5–7): documentos lidos pela IA e espaço do mês,
# e «Acrescentar pacote» (+250 documentos ou +50 GB) — o portal conta, fatura o acerto e devolve a fila à IA.
@frappe.whitelist()
def quotas():
    k = f"orbit_quotas::{frappe.local.site}::{frappe.session.user}"
    v = frappe.cache().get_value(k)
    if v:
        return v
    try:
        v = _pedir("quotas")
    except Exception:  # noqa: BLE001 — portal em baixo: a faixa simplesmente não aparece
        return {"disponivel": False}
    frappe.cache().set_value(k, v, expires_in_sec=600)
    return v


@frappe.whitelist(methods=["POST"])
def pacote(codigo, aceito_custo=0):
    r = _pedir("pacote", codigo=codigo, aceito_custo=bool(int(aceito_custo or 0)))
    if r.get("ok"):
        frappe.cache().delete_keys(f"orbit_quotas::{frappe.local.site}::")
    return r
