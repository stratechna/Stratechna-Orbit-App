# Recibos como os do Moloni (L1 do plano docs/PLANO-ORBIT-UI-MOLONI.md, 23-12-2026)
#
# O recibo do Moloni não tem artigos: Data de emissão · Série · Cliente (ou Fornecedor) · Dados financeiros (Desconto
# financeiro em €, Total pago) · Documentos relacionados (as faturas a liquidar, com o valor conciliado de cada uma e
# «Distribuir automaticamente») · Pagamentos (várias linhas: método, data, valor, observações) · Observações.
#
# No ERPNext é um Payment Entry: «Receive» para clientes (faturas de venda) e «Pay» para fornecedores (faturas de
# compra). As linhas de pagamento ficam na tabela «Pagamento do Recibo» (orbit_pagamentos); o desconto financeiro é uma
# dedução do Payment Entry na conta 682 (concedidos) ou 782 (obtidos) e fica também em orbit_desconto_financeiro.
# Conciliado nas faturas = Total pago + Desconto financeiro (como no Moloni). O recibo de cliente segue para o programa
# certificado como antes (emissao.ao_submeter_pagamento), agora com as linhas de pagamento e o desconto; o de fornecedor
# fica só no Orbit (o recibo é do fornecedor).
import json

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

DT_LINHA = "Pagamento do Recibo"
NOVOS_METODOS = ["Multibanco", "MB Way"]   # os do Moloni que o ERPNext não traz


def garantir():
    """after_migrate: os campos no Payment Entry e os métodos de pagamento do Moloni que faltam."""
    if not frappe.db.exists("DocType", "Payment Entry") or not frappe.db.exists("DocType", DT_LINHA):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    create_custom_fields({
        "Payment Entry": [
            {"fieldname": "orbit_desconto_financeiro", "fieldtype": "Currency", "label": "Desconto financeiro",
             "insert_after": "paid_amount", "read_only": 1, "no_copy": 1, "module": "Orbit"},
            {"fieldname": "orbit_pagamentos", "fieldtype": "Table", "options": DT_LINHA, "label": "Pagamentos",
             "insert_after": "mode_of_payment", "no_copy": 1, "module": "Orbit"},
        ],
        "Mode of Payment": [
            {"fieldname": "orbit_metodo_programa", "fieldtype": "Data", "label": "ID no programa certificado",
             "insert_after": "type", "module": "Orbit",
             "description": "Só quando o nome não chega para o encontrar no programa (ex.: dois «Cartão» no Moloni)."},
        ],
    }, update=True)
    base = frappe.db.exists("Mode of Payment", "Wire Transfer")
    for nome in NOVOS_METODOS:
        if frappe.db.exists("Mode of Payment", nome):
            continue
        d = frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": nome, "type": "Bank", "enabled": 1})
        if base:
            for c in frappe.get_doc("Mode of Payment", base).get("accounts") or []:
                d.append("accounts", {"company": c.company, "default_account": c.default_account})
        d.flags.ignore_permissions = True
        d.insert()


def _rotulo_modo(nome):
    try:
        from orbit.configuracao_pt import mapa
        return (mapa().get("Mode of Payment") or {}).get(nome) or nome
    except Exception:  # noqa: BLE001
        return nome


def _conta_desconto(company, fornecedor):
    """682 descontos de pronto pagamento concedidos (clientes) / 782 obtidos (fornecedores); senão a conta de abates."""
    num, nome = ("782", "pronto pagamento obtidos") if fornecedor else ("682", "pronto pagamento concedidos")
    for f in ({"account_number": num}, {"account_name": ["like", f"%{nome}%"]}, {"name": ["like", f"{num} %"]}):
        c = frappe.get_all("Account", filters={"company": company, "is_group": 0, **f}, pluck="name", limit=1)
        if c:
            return c[0]
    return frappe.db.get_value("Company", company, "write_off_account")


def _guarda(fornecedor):
    from orbit.interface.api import _guarda as g
    g()
    dt = "Purchase Invoice" if fornecedor else "Sales Invoice"
    if not frappe.has_permission("Payment Entry", "create") or not frappe.has_permission(dt, "read"):
        frappe.throw(_("Sem permissão para registar recibos."), frappe.PermissionError)
    return dt


@frappe.whitelist()
def dados(tipo: str = "cliente", parte: str = None):
    """Métodos de pagamento, séries e os documentos em aberto da parte (para «Gerir documentos relacionados»)."""
    fornecedor = tipo == "fornecedor"
    dt = _guarda(fornecedor)
    modos = [{"v": m, "r": _rotulo_modo(m)} for m in
             frappe.get_all("Mode of Payment", filters={"enabled": 1}, pluck="name", order_by="name asc")]
    docs = []
    if parte:
        campo = "supplier" if fornecedor else "customer"
        campos = ["name", "posting_date", "due_date", "grand_total", "outstanding_amount", "currency", "company"]
        meta = frappe.get_meta(dt)
        for c in ("orbit_marca", "orbit_numero_certificado", "bill_no"):
            if meta.has_field(c):
                campos.append(c)
        hoje = nowdate()
        for f in frappe.get_list(dt, filters={campo: parte, "docstatus": 1, "outstanding_amount": [">", 0]},
                                 fields=campos, order_by="posting_date asc, name asc", limit=200):
            docs.append({"name": f.name, "numero": f.get("orbit_numero_certificado") or f.get("bill_no") or f.name,
                         "tipo": "Fatura de fornecedor" if fornecedor else "Fatura", "data": str(f.posting_date),
                         "vencimento": str(f.due_date or ""), "vencida": bool(f.due_date and str(f.due_date) < hoje),
                         "total": flt(f.grand_total), "divida": flt(f.outstanding_amount), "serie": f.get("orbit_marca") or "",
                         "company": f.company})
    series = sorted({d["serie"] for d in docs if d["serie"]})
    return {"modos": modos, "documentos": docs, "series": series,
            "omissao": next((m["v"] for m in modos if m["v"] in ("Wire Transfer", "Transferência Bancária")), modos[0]["v"] if modos else "")}


@frappe.whitelist(methods=["POST"])
def gravar(tipo: str, parte: str, data: str, documentos: str, pagamentos: str, desconto: float = 0,
           observacoes: str = None, submeter: int = 0, name: str = None):
    """Grava (e, com submeter, finaliza) o recibo. documentos=[{name, valor}] (valor conciliado),
    pagamentos=[{metodo, data, valor, observacoes}]. Total pago = soma dos pagamentos;
    conciliado = total pago + desconto financeiro."""
    fornecedor = tipo == "fornecedor"
    dt = _guarda(fornecedor)
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    documentos = [d for d in (json.loads(documentos) if isinstance(documentos, str) else documentos or [])
                  if flt(d.get("valor")) > 0]
    pagamentos = [p for p in (json.loads(pagamentos) if isinstance(pagamentos, str) else pagamentos or [])
                  if flt(p.get("valor")) > 0]
    desconto = round(flt(desconto), 2)
    if not documentos:
        frappe.throw(_("Relacione o recibo com pelo menos um documento (Documentos relacionados)."))
    if not pagamentos:
        frappe.throw(_("Insira pelo menos um pagamento (método, data e valor)."))
    if desconto < 0:
        frappe.throw(_("O desconto financeiro não pode ser negativo."))
    pago = round(sum(flt(p["valor"]) for p in pagamentos), 2)
    conciliado = round(sum(flt(d["valor"]) for d in documentos), 2)
    if conciliado - (pago + desconto) > 0.004:
        frappe.throw(_("O valor conciliado nos documentos ({0}) é maior do que o total pago mais o desconto financeiro ({1}).")
                     .format(frappe.format_value(conciliado, "Currency"), frappe.format_value(pago + desconto, "Currency")))
    if desconto and pago + desconto - conciliado > 0.004:
        frappe.throw(_("Com desconto financeiro, o total pago mais o desconto tem de ser igual ao valor conciliado."))
    info = {}
    for d in documentos:
        v = frappe.db.get_value(dt, d["name"], ["grand_total", "outstanding_amount", "due_date", "docstatus",
                                                "supplier" if fornecedor else "customer", "company",
                                                "orbit_marca" if frappe.get_meta(dt).has_field("orbit_marca") else "name"],
                                as_dict=True)
        if not v or v.docstatus != 1 or v.get("supplier" if fornecedor else "customer") != parte:
            frappe.throw(_("O documento {0} não é deste {1} ou não está fechado.").format(d["name"], "fornecedor" if fornecedor else "cliente"))
        if flt(d["valor"]) - flt(v.outstanding_amount) > 0.004:
            frappe.throw(_("O documento {0} só tem {1} em dívida.").format(d["name"], frappe.format_value(v.outstanding_amount, "Currency")))
        info[d["name"]] = v
    if len({v.company for v in info.values()}) > 1:
        frappe.throw(_("Os documentos são de empresas diferentes: faça um recibo por empresa."))
    if len({v.get("orbit_marca") or "" for v in info.values()}) > 1 and not fornecedor:
        frappe.throw(_("Os documentos são de séries (marcas) diferentes: faça um recibo por série, como no Moloni."))

    if name:
        pe = frappe.get_doc("Payment Entry", name)
        if pe.docstatus != 0:
            frappe.throw(_("Este recibo já está fechado."))
        pe.check_permission("write")
        base = get_payment_entry(dt, documentos[0]["name"])
        for k in ("party_type", "party", "party_name", "paid_from", "paid_to", "paid_from_account_currency",
                  "paid_to_account_currency", "company", "payment_type"):
            pe.set(k, base.get(k))
    else:
        pe = get_payment_entry(dt, documentos[0]["name"])
    principal = max(pagamentos, key=lambda p: flt(p["valor"]))
    pe.mode_of_payment = principal["metodo"]
    # a conta de destino segue o método principal (Numerário → caixa, Transferência → banco)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    conta = None
    if frappe.db.exists("Mode of Payment Account", {"parent": principal["metodo"], "company": pe.company,
                                                    "default_account": ["is", "set"]}):
        conta = (get_bank_cash_account(principal["metodo"], pe.company) or {}).get("account")
    if conta:
        pe.set("paid_from" if fornecedor else "paid_to", conta)
    pe.posting_date = data or nowdate()
    pe.reference_date = data or nowdate()
    pe.reference_no = ((principal.get("observacoes") or "").strip() or f"Recibo de {getdate(pe.posting_date).strftime('%d-%m-%Y')}")[:140]
    pe.set("references", [])
    for d in documentos:
        v = info[d["name"]]
        pe.append("references", {"reference_doctype": dt, "reference_name": d["name"], "total_amount": v.grand_total,
                                 "outstanding_amount": v.outstanding_amount, "allocated_amount": round(flt(d["valor"]), 2),
                                 "due_date": v.due_date})
    pe.paid_amount = pe.received_amount = pago
    pe.set("deductions", [])
    if desconto:
        cc = frappe.get_cached_value("Company", pe.company, "cost_center")
        pe.append("deductions", {"account": _conta_desconto(pe.company, fornecedor), "cost_center": cc,
                                 # no «Pay» o ERPNext conta a diferença ao contrário (desconto obtido)
                                 "amount": -desconto if fornecedor else desconto, "description": "Desconto financeiro"})
    pe.orbit_desconto_financeiro = desconto
    pe.set("orbit_pagamentos", [])
    for p in pagamentos:
        pe.append("orbit_pagamentos", {"metodo": p["metodo"], "data": p.get("data") or pe.posting_date,
                                       "valor": round(flt(p["valor"]), 2), "observacoes": (p.get("observacoes") or "")[:500]})
    if observacoes is not None:
        if pe.meta.has_field("custom_remarks"):
            pe.custom_remarks = 1
        pe.remarks = observacoes
    if hasattr(pe, "set_amounts"):
        pe.set_amounts()
    pe.save() if name else pe.insert()
    if int(submeter):
        pe.submit()
    return {"name": pe.name, "docstatus": pe.docstatus}


@frappe.whitelist()
def ler(name: str):
    """O recibo para o ecrã (cliente ou fornecedor), com o n.º do programa certificado."""
    from orbit.interface.api import _guarda as g
    g()
    pe = frappe.get_doc("Payment Entry", name)
    pe.check_permission("read")
    fornecedor = pe.payment_type == "Pay"
    pags = [{"metodo": p.metodo, "rotulo": _rotulo_modo(p.metodo), "data": str(p.data), "valor": flt(p.valor),
             "observacoes": p.observacoes or ""} for p in pe.get("orbit_pagamentos") or []]
    if not pags:   # recibos de antes da L1: uma linha com o método do recibo
        pags = [{"metodo": pe.mode_of_payment, "rotulo": _rotulo_modo(pe.mode_of_payment), "data": str(pe.posting_date),
                 "valor": flt(pe.paid_amount), "observacoes": pe.reference_no or ""}]
    docs = []
    for r in pe.references:
        num = frappe.db.get_value(r.reference_doctype, r.reference_name, "orbit_numero_certificado") \
            if frappe.get_meta(r.reference_doctype).has_field("orbit_numero_certificado") else None
        if not num and r.reference_doctype == "Purchase Invoice":
            num = frappe.db.get_value("Purchase Invoice", r.reference_name, "bill_no")
        docs.append({"doctype": r.reference_doctype, "name": r.reference_name, "numero": num or r.reference_name,
                     "total": flt(r.total_amount), "divida": flt(r.outstanding_amount), "valor": flt(r.allocated_amount),
                     "serie": frappe.db.get_value(r.reference_doctype, r.reference_name, "orbit_marca")
                     if frappe.get_meta(r.reference_doctype).has_field("orbit_marca") else ""})
    numero = frappe.db.get_value("Documento Certificado", {"documento_tipo": "Payment Entry", "documento": name},
                                 ["numero", "estado"], as_dict=True) if frappe.db.table_exists("Documento Certificado") else None
    return {"name": pe.name, "docstatus": pe.docstatus, "tipo": "fornecedor" if fornecedor else "cliente",
            "payment_type": pe.payment_type, "parte": pe.party, "parte_nome": pe.party_name, "data": str(pe.posting_date),
            "pago": flt(pe.paid_amount), "desconto": flt(pe.get("orbit_desconto_financeiro")) or
            sum(flt(x.amount) for x in pe.get("deductions") or []), "pagamentos": pags, "documentos": docs,
            "observacoes": pe.remarks or "", "numero": (numero or {}).get("numero") or "", "envio": (numero or {}).get("estado") or "",
            "certificado": pe.get("orbit_documento_certificado") or ""}


def pagamentos_para_programa(pe) -> list:
    """As linhas de pagamento do recibo para o adaptador: [{metodo (nome), rotulo, id, data, valor, observacoes}]."""
    out = []
    for p in pe.get("orbit_pagamentos") or []:
        out.append({"metodo": p.metodo, "rotulo": _rotulo_modo(p.metodo),
                    "id": frappe.db.get_value("Mode of Payment", p.metodo, "orbit_metodo_programa") or "",
                    "data": str(p.data), "valor": flt(p.valor), "observacoes": p.observacoes or ""})
    return out
