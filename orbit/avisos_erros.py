"""Avisos de erro do que corre sozinho no Orbit (09-12-2026; docs/PLANO-FLUXOS-INFORMACAO-ORBIT.md, F3).

Achado A3 do levantamento de 08-12: os erros da faturação certificada, da sincronização com o programa, da leitura
das encomendas das lojas e das correcções enviadas ao importador ficavam só em campos de estado e no registo de erros —
ninguém era avisado (o email «Error Log» do Frappe está desligado de propósito: era um email por cada erro).

Aqui, uma só porta:
- sino (Notification Log «Alert») ao gestor do tenant (`orbit_fluxos_gestor`, o mesmo dos fluxos), na língua do Orbit;
- email à equipa técnica da Stratechna pela porta única dos avisos internos do portal (tic@, nunca suporte@), assinado
  com o segredo do Orbit — o tenant de um cliente não envia nada pelas caixas dele;
- uma vez por chave a cada 24 h; `resolvido(chave)` volta a armar o aviso quando a coisa recupera.

Nunca deita abaixo quem chama.
"""
from __future__ import annotations

import hashlib
import hmac
import json

import frappe

PRAZO = 24 * 3600
PAI = "__orbit_avisos_erro"


def _chave_cache(chave: str) -> str:
    return "orbit_aviso_erro:" + hashlib.sha1(chave.encode()).hexdigest()


def avisar(chave: str, titulo: str, detalhe: str = "", ligacao: str | None = None, area: str = "") -> bool:
    """Avisa uma vez por `chave` a cada 24 h. Devolve True se avisou."""
    try:
        c = frappe.cache()
        if c.get_value(_chave_cache(chave)) or _avisado_na_bd(chave):
            return False
        c.set_value(_chave_cache(chave), 1, expires_in_sec=PRAZO)
        _marcar_na_bd(chave)
        from orbit.fluxos_crm import gestor
        g = gestor()
        if g and g != "Administrator":
            frappe.get_doc({"doctype": "Notification Log", "type": "Alert", "for_user": g, "from_user": "Administrator",
                            "subject": frappe.utils.escape_html(titulo)[:140],
                            "email_content": frappe.utils.escape_html(detalhe or "")[:2000],
                            "link": ligacao or ""}).insert(ignore_permissions=True)
        frappe.enqueue("orbit.avisos_erros._ao_portal", queue="short", enqueue_after_commit=True,
                       titulo=titulo, detalhe=detalhe, ligacao=ligacao, area=area)
        return True
    except Exception:  # noqa: BLE001 — um aviso nunca parte o trabalho
        frappe.log_error(title="Orbit: aviso de erro")
        return False


def _avisado_na_bd(chave: str) -> bool:
    """10-12-2026: a cache perde-se (o Orbit da JF avisava de hora a hora); a marca das 24 h fica também na BD."""
    v = frappe.db.sql("select defvalue from `tabDefaultValue` where parent=%s and defkey=%s",
                      (PAI, _chave_cache(chave)))
    if not v:
        return False
    try:
        return frappe.utils.time_diff_in_seconds(frappe.utils.now_datetime(), v[0][0]) < PRAZO
    except Exception:  # noqa: BLE001
        return False


def _marcar_na_bd(chave: str) -> None:
    k = _chave_cache(chave)
    frappe.db.sql("delete from `tabDefaultValue` where parent=%s and defkey=%s", (PAI, k))
    frappe.db.add_default(k, str(frappe.utils.now_datetime()), parent=PAI)


def resolvido(chave: str) -> None:
    try:
        frappe.cache().delete_value(_chave_cache(chave))
        frappe.db.sql("delete from `tabDefaultValue` where parent=%s and defkey=%s", (PAI, _chave_cache(chave)))
    except Exception:  # noqa: BLE001
        pass


def _ao_portal(titulo: str, detalhe: str, ligacao: str | None, area: str):
    import requests
    conf = frappe.conf
    seg = conf.get("orbit_portal_segredo")
    if not seg:
        return
    base = (conf.get("orbit_portal_url") or "https://portal.stratechna.com").rstrip("/")
    site = frappe.local.site
    url_site = frappe.utils.get_url().rstrip("/")
    if ligacao and ligacao.startswith("/"):
        ligacao = url_site + ligacao
    corpo = json.dumps({"tenant": conf.get("orbit_inquilino") or site, "site": site, "area": area, "titulo": titulo[:200],
                        "detalhe": (detalhe or "")[:4000], "ligacao": ligacao or url_site}, ensure_ascii=False).encode()
    try:
        r = requests.post(f"{base}/api/v1/orbit/aviso-erro", data=corpo, timeout=20,
                          headers={"Content-Type": "application/json",
                                   "X-Orbit-Assinatura": hmac.new(seg.encode(), corpo, hashlib.sha256).hexdigest()})
        if r.status_code >= 300:
            frappe.logger("orbit").warning(f"aviso de erro ao portal: HTTP {r.status_code}")
    except Exception as e:  # noqa: BLE001
        frappe.logger("orbit").warning(f"aviso de erro ao portal: {e}")
