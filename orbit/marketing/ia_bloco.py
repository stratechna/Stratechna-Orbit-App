"""«Reescrever este bloco» no editor de newsletters (F5, 04-12-2026; docs/PLANO-EDITOR-NEWSLETTERS-ARRASTAR.md).

Os textos de UM bloco vão ao portal (`POST /api/v1/orbit/ia-bloco`, corpo assinado como as outras pontes do Orbit) com
o pedido da pessoa; voltam reescritos e o editor põe-nos no bloco — nada é gravado até «Guardar», e «Desfazer» repõe.
Paga a conta do tenant pelos créditos de IA (regra de 02-12: quem não tem o serviço vê «não subscrito»).
"""

import hashlib
import hmac
import json

import frappe

CAMPOS_DE_TEXTO = ("rotulo", "titulo", "subtitulo", "texto", "titulo_2", "texto_2", "botao_texto", "botao_texto_2", "alt")


@frappe.whitelist(methods=["POST"])
def reescrever(bloco, pedido: str = "", marca: str | None = None) -> dict:
    frappe.has_permission("Campanha de Marketing", "write", throw=True)
    b = json.loads(bloco) if isinstance(bloco, str) else dict(bloco or {})
    campos = {k: b[k] for k in CAMPOS_DE_TEXTO if isinstance(b.get(k), str) and b[k].strip()}
    if not campos:
        frappe.throw("Este bloco não tem texto para reescrever.")
    base = (frappe.conf.get("orbit_portal_url") or "").rstrip("/")
    seg = frappe.conf.get("orbit_portal_segredo")
    if not base or not seg:
        frappe.throw("O Orbit não está ligado ao portal: a IA não está disponível.")
    import requests
    from orbit.portal import site_real
    corpo = json.dumps({"site": site_real(), "campos": campos, "pedido": (pedido or "")[:500], "marca": marca,
                        "tipo": b.get("tipo")}, ensure_ascii=False).encode()
    r = requests.post(f"{base}/api/v1/orbit/ia-bloco", data=corpo, timeout=90,
                      headers={"Content-Type": "application/json",
                               "X-Orbit-Assinatura": hmac.new(seg.encode(), corpo, hashlib.sha256).hexdigest()})
    if r.status_code == 403:
        return {"nao_subscrito": True}
    if r.status_code == 402:
        frappe.throw("A conta não tem créditos de IA. Pode carregar créditos no portal, em «Créditos de IA».")
    if r.status_code >= 300:
        frappe.log_error(title="orbit.marketing.ia_bloco", message=f"{r.status_code} {r.text[:500]}")
        frappe.throw("A IA não conseguiu reescrever o bloco agora. Tente outra vez daqui a pouco.")
    novos = (r.json() or {}).get("campos") or {}
    return {"campos": {k: v for k, v in novos.items() if k in campos}}
