"""O PDF certificado no Orbit e o fim da impressão nativa das faturas (21-12-2026, lacunas L5 e L7).

- Depois de emitido em modo Real, o PDF do programa certificado fica ANEXADO ao documento do Orbit (ficheiro
  privado) e o ATCUD é copiado para a fatura. Se o programa não o der logo, o trabalho de 15 em 15 min tenta outra vez.
- Com uma ligação activa, a fatura e a guia submetidas já não se imprimem pelo formato do ERPNext (não são documentos
  certificados): o PDF é sempre o do programa, servido por `pdf_certificado`.
"""
from __future__ import annotations

import html
import re
from urllib.parse import urljoin

import frappe
import requests

DC = "Documento Certificado"
LOCAL = "/private/files/"


def _nome_ficheiro(dc) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", dc.numero or dc.documento).strip("-") or dc.name
    return f"{base}.pdf"


def anexar(dc, ad) -> str | None:
    """Descarrega o PDF do programa e anexa-o ao documento do Orbit. Devolve o endereço local, ou None."""
    if (dc.pdf_url or "").startswith(LOCAL):
        return dc.pdf_url
    from orbit.faturacao.base import ErroFaturacao
    try:
        url = ad.obter_pdf(dc.tipo, dc.id_externo)
        r = requests.get(url, timeout=40)
        r.raise_for_status()
        conteudo = r.content
        if not conteudo.startswith(b"%PDF"):
            # o Moloni devolve uma página de descarga; o PDF está na ligação «getDownload» dessa página
            m = re.search(r'((?:https?://[^"\'\s]*/)?index\.php\?action=getDownload[^"\'\s]*)', r.text)
            if m:
                r = requests.get(urljoin(r.url, html.unescape(m.group(1))), timeout=40)
                r.raise_for_status()
                conteudo = r.content
    except (ErroFaturacao, requests.RequestException) as e:
        frappe.log_error(f"PDF certificado de {dc.name}: {e}", "Orbit faturação — PDF")
        return None
    if not conteudo.startswith(b"%PDF"):
        frappe.log_error(f"PDF certificado de {dc.name}: o programa não devolveu um PDF ({conteudo[:80]!r})",
                         "Orbit faturação — PDF")
        return None
    f = frappe.get_doc({"doctype": "File", "file_name": _nome_ficheiro(dc), "is_private": 1, "content": conteudo,
                        "attached_to_doctype": dc.documento_tipo, "attached_to_name": dc.documento})
    f.flags.ignore_permissions = True
    f.insert()
    frappe.db.set_value(DC, dc.name, "pdf_url", f.file_url, update_modified=False)
    dc.pdf_url = f.file_url
    return f.file_url


def copiar_atcud(dc):
    if dc.atcud and frappe.get_meta(dc.documento_tipo).has_field("orbit_atcud"):
        frappe.db.set_value(dc.documento_tipo, dc.documento, "orbit_atcud", dc.atcud, update_modified=False)


def em_falta():
    """De 15 em 15 min: os documentos emitidos que ainda não têm o PDF anexado."""
    from orbit.faturacao.ligacao import adaptador_de, da_empresa
    faltam = frappe.db.sql(f"""select name from `tab{DC}` where estado = 'Emitido' and coalesce(id_externo, '') != ''
        and coalesce(pdf_url, '') not like %s order by modified desc limit 20""", (LOCAL + "%",), pluck=True)
    for nome in faltam:
        dc = frappe.get_doc(DC, nome)
        lig = da_empresa(dc.company)
        if lig and lig.modo == "Real":
            anexar(dc, adaptador_de(lig))
            frappe.db.commit()


def certificado_de(doctype, name):
    return frappe.db.get_value(DC, {"documento_tipo": doctype, "documento": name, "estado": ["in", ["Emitido", "Anulado"]]},
                               ["name"], as_dict=True)


@frappe.whitelist()
def pdf_certificado(doctype: str, name: str):
    """O PDF do programa certificado de uma fatura, nota de crédito, guia ou recibo (o único que vale)."""
    if doctype not in ("Sales Invoice", "Delivery Note", "Payment Entry"):
        frappe.throw("Tipo de documento sem PDF certificado.")
    frappe.has_permission(doctype, "read", name, throw=True)
    c = certificado_de(doctype, name)
    if not c and frappe.db.exists(DC, {"documento_tipo": doctype, "documento": name, "estado": "Rascunho (ensaio)"}):
        frappe.throw("Documento de ensaio: está em rascunho no programa certificado, que só dá o PDF depois de emitido.")
    if not c:
        frappe.throw("Este documento ainda não foi emitido no programa certificado: o PDF aparece logo que for.")
    dc = frappe.get_doc(DC, c.name)
    url = dc.pdf_url if (dc.pdf_url or "").startswith(LOCAL) else None
    if not url:
        from orbit.faturacao.ligacao import adaptador_de, da_empresa
        lig = da_empresa(dc.company)
        url = anexar(dc, adaptador_de(lig)) if lig else None
        frappe.db.commit()
    if not url:
        frappe.throw("O programa certificado ainda não deu o PDF; tente daqui a uns minutos.")
    f = frappe.get_doc("File", {"file_url": url})
    from orbit.interface.doc_vista import registar_descarga   # 24-12-2026 (L2): no histórico do documento
    registar_descarga(doctype, name)
    frappe.local.response.filename = f.file_name
    frappe.local.response.filecontent = f.get_content()
    frappe.local.response.type = "pdf"


def antes_de_imprimir(doc, method=None, *args, **kwargs):
    """before_print da fatura e da guia: com ligação activa, a submetida não se imprime pelo ERPNext."""
    if doc.docstatus != 1 or doc.flags.get("orbit_permitir_impressao"):
        return
    from orbit.faturacao.ligacao import da_empresa
    if not da_empresa(doc.get("company")):
        return
    frappe.throw("Este documento é emitido pelo programa certificado: o PDF que vale é o dele (número e ATCUD "
                 "da AT). Use o botão «PDF» do Orbit, que serve o PDF certificado.", title="PDF certificado")


def anexo_certificado(doctype, name) -> str | None:
    """Para o email do Orbit: o nome do File do PDF certificado, se existir."""
    c = certificado_de(doctype, name) if doctype in ("Sales Invoice", "Delivery Note", "Payment Entry") else None
    if not c:
        return None
    url = frappe.db.get_value(DC, c.name, "pdf_url") or ""
    return frappe.db.get_value("File", {"file_url": url}, "name") if url.startswith(LOCAL) else None
