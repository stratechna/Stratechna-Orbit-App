"""«Converter em…» nos documentos de venda, como no Moloni (23-12-2026, pedido do Vítor).

Um só menu em cada documento com o que se pode gerar a partir dele:

- Orçamento → Encomenda, Fatura (o orçamento em rascunho fecha-se ao converter, como no Moloni o orçamento
  finalizado é que se converte);
- Encomenda → Fatura, Guia de transporte, Recibo de adiantamento (e o resto do «Criar» do ERPNext);
- Guia de transporte → Fatura, Guia de devolução;
- Fatura → Recibo, Guia de transporte (a guia feita depois, associada à fatura), Nota de crédito.

As conversões são as funções do ERPNext (`erp.criar_de`), que já ligam as linhas ao documento de origem; o
documento novo leva também `orbit_origens`, para aparecer em «Documentos associados» nos dois sentidos. Cada opção
vem com o motivo por que não está disponível (já faturada, já paga, já tem guia…), em vez de simplesmente faltar.
"""
import frappe
from frappe import _
from frappe.utils import flt

from orbit.interface.api import _guarda
from orbit.interface import erp as E

# rótulos à Moloni (os do ERPNext ficam para os outros destinos)
ROTULOS = {
    ("Quotation", "Sales Order"): "Encomenda",
    ("Quotation", "Sales Invoice"): "Fatura",
    ("Sales Order", "Sales Invoice"): "Fatura",
    ("Sales Order", "Delivery Note"): "Guia de transporte",
    ("Sales Order", "pe"): "Recibo de adiantamento",
    ("Delivery Note", "Sales Invoice"): "Fatura",
    ("Delivery Note", "devolucao"): "Guia de devolução",
    ("Sales Invoice", "pe"): "Recibo",
    ("Sales Invoice", "Delivery Note"): "Guia de transporte",
    ("Sales Invoice", "devolucao"): "Nota de crédito",
}
ORDEM = ["Sales Order", "Sales Invoice", "pe", "Delivery Note", "devolucao"]
VENDAS = ("Quotation", "Sales Order", "Delivery Note", "Sales Invoice")


def _guias_da_fatura(nome) -> list:
    return frappe.get_all("Delivery Note Item", filters={"against_sales_invoice": nome, "docstatus": 1},
                          pluck="parent", distinct=True)


def _motivo(doctype, d, chave) -> str:
    """Porque esta conversão não está disponível agora («» = está)."""
    if doctype == "Quotation":
        if d.status == "Lost":
            return "Orçamento perdido"
        if chave == "Sales Order" and d.status == "Ordered":
            return "Já tem encomenda"
    elif doctype == "Sales Order":
        if d.status in ("Closed", "On Hold"):
            return "Encomenda fechada" if d.status == "Closed" else "Encomenda em espera"
        if chave == "Sales Invoice" and flt(d.per_billed) >= 99.99:
            return "Já faturada"
        if chave == "Delivery Note" and flt(d.per_delivered) >= 99.99:
            return "Já enviada"
    elif doctype == "Delivery Note":
        if chave == "Sales Invoice" and flt(d.per_billed) >= 99.99:
            return "Já faturada"
        if chave == "devolucao" and d.status == "Return Issued":
            return "Já devolvida"
    elif doctype == "Sales Invoice":
        if chave == "pe" and flt(d.outstanding_amount) <= 0:
            return "Já paga"
        if chave == "Delivery Note":
            if d.update_stock:
                return "Esta fatura já tirou o stock (vale como guia)"
            g = _guias_da_fatura(d.name)
            if g:
                return "Já tem a guia " + ", ".join(g)
        if chave == "devolucao" and d.status == "Credit Note Issued":
            return "Já tem nota de crédito"
    return ""


@frappe.whitelist()
def conversoes(doctype: str, name: str):
    _guarda()
    if not name or not frappe.db.exists(doctype, name):
        return []
    d = frappe.get_doc(doctype, name)
    d.check_permission("read")
    if d.docstatus == 2 or d.get("is_return"):
        return []
    if d.docstatus == 0 and doctype != "Quotation":
        return []   # só um documento emitido se converte; o orçamento em rascunho fecha-se ao converter
    ops = {o["chave"]: o for o in E._opcoes(doctype)}
    chaves = [c for c in ORDEM if c in ops] + [c for c in ops if c not in ORDEM]
    out = []
    for c in chaves:
        o = ops[c]
        if not frappe.has_permission(o["doctype"], "create"):
            continue
        try:
            frappe.get_attr(o["metodo"])
        except Exception:  # noqa: BLE001 — método que esta versão do ERPNext não tem
            continue
        out.append({"chave": c, "destino": o["doctype"], "rotulo": ROTULOS.get((doctype, c), o["rotulo"]),
                    "motivo": _motivo(doctype, d, c) if d.docstatus == 1 else "",
                    "fechar": d.docstatus == 0})
    if doctype == "Sales Invoice":
        # 24-12-2026 (L3), como no Moloni: a fatura-recibo e a simplificada só passam a nota de crédito; a fatura
        # também a nota de débito; a nota de débito a recibo e nota de crédito
        from orbit.faturacao.tipos import COM_PAGAMENTOS, tipo_fatura
        t = tipo_fatura(d)
        if t in COM_PAGAMENTOS:
            out = [o for o in out if o["chave"] == "devolucao"]
        elif t == "nota_debito":
            out = [o for o in out if o["chave"] in ("pe", "devolucao")]
        elif frappe.has_permission("Sales Invoice", "create"):
            i = next((n for n, o in enumerate(out) if o["chave"] == "devolucao"), len(out))
            out.insert(i + 1, {"chave": "nota_debito", "destino": "Sales Invoice", "rotulo": "Nota de débito",
                               "motivo": "", "fechar": False})
    elif doctype == "Purchase Invoice":
        # 26-12-2026 (L4): a fatura simplificada de fornecedor já vem paga — só passa a nota de crédito
        from orbit.faturacao.tipos import tipo_compra
        if tipo_compra(d) == "fatura_simplificada":
            out = [o for o in out if o["chave"] == "devolucao"]
        for o in out:
            if o["chave"] == "devolucao":
                o["rotulo"] = "Nota de crédito de fornecedor"
    return out


def _nota_debito(d) -> dict:
    """A nota de débito por gravar, associada à fatura: o cliente, a marca e a empresa da fatura, sem linhas."""
    nd = frappe.new_doc("Sales Invoice")
    for k in ("company", "customer", "customer_name", "currency", "selling_price_list", "taxes_and_charges",
              "customer_address", "orbit_marca", "cost_center"):
        if d.get(k) and nd.meta.has_field(k):
            nd.set(k, d.get(k))
    nd.orbit_tipo_doc = "Nota de débito"
    nd.is_debit_note = 1
    nd.return_against = d.name
    nd.posting_date = frappe.utils.nowdate()
    nd.set_missing_values()
    nd.set("items", [])
    return nd.as_dict(convert_dates_to_str=True)


@frappe.whitelist(methods=["POST"])
def converter(doctype: str, name: str, chave: str):
    """O documento novo por gravar. O orçamento em rascunho fecha-se primeiro."""
    _guarda()
    d = frappe.get_doc(doctype, name)
    if d.docstatus == 0:
        if doctype != "Quotation":
            frappe.throw(_("Emita o documento antes de o converter."))
        d.check_permission("submit")
        d.submit()
    elif d.docstatus == 2:
        frappe.throw(_("Documento anulado."))
    if chave == "nota_debito":
        if doctype != "Sales Invoice" or d.get("is_return"):
            frappe.throw(_("A nota de débito nasce de uma fatura."))
        return {"doc": _nota_debito(d), "doctype": "Sales Invoice", "fechado": True}
    m = _motivo(doctype, d, chave)
    if m:
        frappe.throw(m)
    r = E.criar_de(doctype, name, chave)
    novo = r.get("doc") or {}
    if r.get("doctype") in ("Sales Invoice", "Delivery Note", "Sales Order") and \
            frappe.get_meta(r["doctype"]).has_field("orbit_origens"):
        novo["orbit_origens"] = f"{doctype}|{name}"
    if doctype == "Sales Invoice" and r.get("doctype") == "Delivery Note" and d.get("orbit_marca"):
        novo["orbit_marca"] = d.orbit_marca
    return {"doc": novo, "doctype": r.get("doctype"), "fechado": d.docstatus == 1}
