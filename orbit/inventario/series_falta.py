"""Unidades em stock sem número de série conhecido (30-12-2026, pedido do Vítor para o inventário da Arnox).

O ERPNext exige um número por unidade nos artigos com «Tem Nº de Série». Quando o inventário entra sem os números, cada
unidade fica com uma marca provisória «SEM-NS-<artigo>-<n>». O número verdadeiro pede-se ao emitir a fatura ou a guia:
quem emite escreve-o ou lê-o com o leitor, e a marca provisória passa a esse número (a unidade é a mesma).
Um aparelho que não tenha chapa segue com a marca provisória, escolhida de propósito na linha; ela nunca sai nos documentos.
"""
import re

import frappe

PREFIXO = "SEM-NS-"


def provisorio(numero) -> bool:
    return str(numero or "").startswith(PREFIXO)


def lista(linha) -> list:
    return [x.strip() for x in re.split(r"[\n,]+", linha.get("serial_no") or "") if x.strip()]


def em_falta(linhas, com_serie, fatura: bool) -> list:
    """[(nome do artigo, escritos, precisos)] das linhas que ainda não têm um número por unidade.
    A fatura de uma guia não os volta a pedir: ficaram na guia."""
    r = []
    for l in linhas:
        if l.get("item_code") not in com_serie or l.get("serial_and_batch_bundle") or (fatura and (l.get("dn_detail") or l.get("delivery_note"))):
            continue
        n, q = len(set(lista(l))), int(abs(l.get("stock_qty") or l.get("qty") or 0))
        if n != q:
            r.append((l.get("item_name") or l.get("item_code"), n, q))
    return r


def _com_serie(doc) -> set:
    cods = list({l.item_code for l in doc.items if l.item_code})
    return set(frappe.get_all("Item", filters={"name": ["in", cods], "has_serial_no": 1}, pluck="name")) if cods else set()


def exigir(doc):
    """Ao emitir pelo /orbit: fatura ou guia de venda sem todos os números de série não sai."""
    if doc.doctype not in ("Sales Invoice", "Delivery Note") or doc.get("is_return") or doc.get("is_debit_note"):
        return
    f = em_falta(doc.items, _com_serie(doc), doc.doctype == "Sales Invoice")
    if f:
        frappe.throw("Faltam números de série — escreva ou leia um por unidade: "
                     + "; ".join(f"{n} ({a} de {q})" for n, a, q in f) + ".")


def dar_numeros(doc, method=None):
    """before_validate, só ao submeter e só quando o stock sai: o número escrito que ainda não existe toma o lugar de uma
    unidade sem número do mesmo artigo e armazém."""
    if doc.docstatus != 1 or doc.get("is_return") or (doc.doctype == "Sales Invoice" and not doc.get("update_stock")):
        return
    com = _com_serie(doc)
    usados = {x for l in doc.items for x in lista(l)}
    for l in doc.items:
        if l.item_code not in com:
            continue
        for n in lista(l):
            ja = frappe.db.get_value("Serial No", n, ["item_code", "status", "warehouse"], as_dict=True)
            # um número que só ficou de uma entrada anulada (Inactive, sem armazém) volta a poder ser dado
            livre = bool(ja and ja.item_code == l.item_code and ja.status == "Inactive" and not ja.warehouse)
            if provisorio(n) or (ja and not livre):
                continue
            livres = [s for s in frappe.get_all("Serial No", filters={"item_code": l.item_code, "warehouse": l.warehouse, "status": "Active",
                                                                      "name": ["like", PREFIXO + "%"]}, pluck="name", order_by="creation asc, name asc")
                      if s not in usados]
            if not livres:
                frappe.throw(f"O número de série {n} não está em stock de {l.item_name or l.item_code} no armazém {l.warehouse}, "
                             "nem há unidades sem número a que o dar.")
            if livre:
                antigo = f"{n}-ANULADO"
                frappe.rename_doc("Serial No", n, antigo, force=True, show_alert=False)
                frappe.db.set_value("Serial No", antigo, "serial_no", antigo, update_modified=False)
            frappe.rename_doc("Serial No", livres[0], n, force=True, show_alert=False)
            frappe.db.set_value("Serial No", n, "serial_no", n, update_modified=False)
